import hashlib
import os
import secrets
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Annotated

from argon2.exceptions import VerifyMismatchError
from fastapi import Depends, FastAPI, Request
from fastapi.responses import RedirectResponse
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
from sqlalchemy import delete, func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from .access import ROLES, allowed, engine, hasher, new_account, record
from .models import Account, WebSession

FRONT = Path(__file__).resolve().parents[1] / "frontend"
views = Jinja2Templates(directory=FRONT)
views.env.globals.update(roles=ROLES, allowed=allowed)
app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)
app.mount("/static", StaticFiles(directory=FRONT / "static"), name="static")
SECURE = os.getenv("CRM_LOCAL_HTTP") != "1"
COOKIE = "__Host-crm" if SECURE else "crm"
TTL = 12 * 3600
DUMMY = hasher.hash(secrets.token_urlsafe())


def digest(value: str):
    return hashlib.sha256(value.encode()).hexdigest()


def cookie(response, key, value, age=TTL):
    response.set_cookie(key, value, max_age=age, httponly=True, secure=SECURE, samesite="lax")
    return response


def page(request, template, status=200, **values):
    return views.TemplateResponse(
        request=request, name=template, context=values, status_code=status
    )


class Problem(Exception):
    def __init__(self, status, message):
        self.status, self.message = status, message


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


def database():
    with Session(engine) as db:
        yield db


DB = Annotated[Session, Depends(database)]


async def form_data(request: Request):
    async with request.form(max_files=0, max_fields=8) as form:
        return dict(form)


Form = Annotated[dict, Depends(form_data)]


def csrf_check(form, expected):
    if not expected or not secrets.compare_digest(form.get("csrf", "").encode(), expected.encode()):
        raise Problem(403, "Обновите страницу и повторите действие.")


def session_key(request):
    return digest(request.cookies.get(COOKIE, ""))


def csrf(request):
    return digest("csrf:" + request.cookies.get(COOKIE, ""))


def authorize(request, db, action, form=None):
    if form is not None:
        csrf_check(form, csrf(request))
    user = db.scalar(
        select(Account)
        .join(WebSession)
        .where(WebSession.token_hash == session_key(request), WebSession.expires_at > func.now())
    )
    if not user or not allowed(user, action):
        raise Problem(
            403, "Для этого действия нужен доступ. Войдите под подходящей учётной записью."
        )
    return user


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


@app.get("/schedule")
def schedule(request: Request, db: DB):
    user = authorize(request, db, "schedule.read")
    return page(request, "schedule.html", user=user, csrf=csrf(request))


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
