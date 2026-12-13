import asyncio
import os
import secrets
from contextlib import asynccontextmanager
from datetime import UTC, datetime, timedelta

from argon2.exceptions import VerifyMismatchError
from fastapi import FastAPI, Request
from fastapi.responses import RedirectResponse
from fastapi.staticfiles import StaticFiles
from sqlalchemy import delete, func, select
from sqlalchemy.exc import IntegrityError

from . import client_routes, reminders, telegram
from .access import allowed, hasher, new_account, record
from .models import Account, WebSession
from .schedule_routes import router
from .web import (
    COOKIE,
    DB,
    FRONT,
    SECURE,
    TTL,
    Form,
    Problem,
    authorize,
    cookie,
    csrf,
    csrf_check,
    digest,
    page,
    session_key,
)


@asynccontextmanager
async def lifespan(app):
    cleanup = asyncio.create_task(telegram.cleanup())
    stop = asyncio.Event()
    worker = asyncio.create_task(reminders.run(stop)) if os.getenv("TELEGRAM_BOT_TOKEN") else None
    try:
        yield
    finally:
        stop.set()
        cleanup.cancel()
        await asyncio.gather(cleanup, return_exceptions=True)
        if worker:
            await worker


app = FastAPI(lifespan=lifespan, docs_url=None, redoc_url=None, openapi_url=None)
app.mount("/static", StaticFiles(directory=FRONT / "static"), name="static")
app.include_router(router)
app.include_router(client_routes.router)
app.include_router(telegram.router)
DUMMY = hasher.hash(secrets.token_urlsafe())


@app.exception_handler(Problem)
async def error_page(request: Request, exc: Problem):
    return page(request, "error.html", exc.status, error=exc.message)


@app.middleware("http")
async def headers(request: Request, call_next):
    response = await call_next(request)
    response.headers["Cache-Control"] = "no-store"
    response.headers["Content-Security-Policy"] = (
        "default-src 'self'; base-uri 'none'; frame-ancestors 'none'; form-action 'self'"
    )
    response.headers["X-Content-Type-Options"] = "nosniff"
    return response


def login_form(request, error=None):
    token = secrets.token_urlsafe()
    return cookie(
        page(request, "login.html", 400 if error else 200, csrf=token, error=error),
        COOKIE + "-login",
        token,
        1800,
    )


@app.get("/login")
def login(request: Request):
    return login_form(request)


@app.post("/login")
def sign_in(request: Request, db: DB, form: Form):
    csrf_check(form, request.cookies.get(COOKIE + "-login"))
    login = form.get("login", "").strip().casefold()
    if not login.isprintable() or len(login) > 80:
        return login_form(request, "Не удалось войти. Проверьте логин и пароль.")
    user = db.scalar(select(Account).where(Account.login == login).with_for_update())
    try:
        hasher.verify(user.password_hash if user else DUMMY, form.get("password", ""))
    except VerifyMismatchError:
        user = None
    if not user or not user.active:
        return login_form(request, "Не удалось войти. Проверьте логин и пароль.")
    token = secrets.token_urlsafe()
    db.execute(
        delete(WebSession).where(
            (WebSession.expires_at <= func.now()) | (WebSession.token_hash == session_key(request))
        )
    )
    db.add(
        WebSession(
            token_hash=digest(token),
            account_id=user.id,
            expires_at=datetime.now(UTC) + timedelta(seconds=TTL),
        )
    )
    target = "/team" if allowed(user, "team.read") else "/schedule"
    db.commit()
    response = RedirectResponse(target, 303)
    response.delete_cookie(COOKIE + "-login", secure=SECURE)
    return cookie(response, COOKIE, token)


@app.post("/logout")
def logout(request: Request, db: DB, form: Form):
    csrf_check(form, csrf(request))
    db.execute(delete(WebSession).where(WebSession.token_hash == session_key(request)))
    db.commit()
    response = RedirectResponse("/login", 303)
    response.delete_cookie(COOKIE, secure=SECURE)
    return response


@app.get("/")
def index(request: Request, db: DB):
    try:
        user = authorize(request, db, "schedule.read")
    except Problem:
        return RedirectResponse("/login", 303)
    return RedirectResponse("/team" if allowed(user, "team.read") else "/schedule", 303)


@app.get("/team")
def team(request: Request, db: DB):
    user = authorize(request, db, "team.read")
    members = db.scalars(select(Account).order_by(Account.id)).all()
    return page(request, "team.html", user=user, csrf=csrf(request), members=members)


def check_role(form):
    role = form.get("role")
    if role not in ("employee", "admin"):
        raise Problem(400, "Выберите сотрудника или администратора.")
    return role


@app.post("/team")
def create_member(request: Request, db: DB, form: Form):
    actor = authorize(request, db, "team.create", form)
    try:
        member = new_account(form.get("login", ""), form.get("password", ""), check_role(form))
        db.add(member)
        db.flush()
    except ValueError as exc:
        raise Problem(400, str(exc)) from exc
    except IntegrityError as exc:
        if exc.orig.sqlstate != "23505":
            raise
        raise Problem(409, "Этот логин уже занят. Выберите другой.") from exc
    record(db, actor, "team.create", member)
    db.commit()
    return RedirectResponse("/team", 303)


def editable(db, member_id):
    if not 1 <= member_id <= 2147483647:
        raise Problem(404, "Участник не найден.")
    member = db.get(Account, member_id, with_for_update=True)
    if not member:
        raise Problem(404, "Участник не найден.")
    if member.role == "owner":
        raise Problem(403, "Нельзя изменить доступ владельца.")
    return member


def change(db, actor, member, field, value):
    if getattr(member, field) != value:
        setattr(member, field, value)
        db.execute(delete(WebSession).where(WebSession.account_id == member.id))
        record(db, actor, f"team.{field}.{value}", member)
        db.commit()
    return RedirectResponse("/team", 303)


@app.post("/team/{member_id}/role")
def role(request: Request, member_id: int, db: DB, form: Form):
    actor = authorize(request, db, "team.role", form)
    return change(db, actor, editable(db, member_id), "role", check_role(form))


@app.post("/team/{member_id}/status")
def status(request: Request, member_id: int, db: DB, form: Form):
    actor = authorize(request, db, "team.status", form)
    member = editable(db, member_id)
    if form.get("active") not in ("true", "false"):
        raise Problem(400, "Некорректный статус.")
    return change(db, actor, member, "active", form["active"] == "true")
