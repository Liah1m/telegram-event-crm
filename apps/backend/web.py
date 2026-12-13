import hashlib
import os
import secrets
from pathlib import Path
from typing import Annotated

from fastapi import Depends, Request
from fastapi.templating import Jinja2Templates
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from .access import ROLES, allowed, engine
from .models import Account, WebSession

FRONT = Path(__file__).resolve().parents[1] / "frontend"
views = Jinja2Templates(directory=FRONT / "templates")
views.env.globals.update(roles=ROLES, allowed=allowed)
SECURE = os.getenv("CRM_LOCAL_HTTP") != "1"
COOKIE = "__Host-crm" if SECURE else "crm"
TTL = 12 * 3600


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
