"""Вебхук и локальный транспорт Telegram с общей транзакцией обработки."""

import asyncio
import contextlib
import json
import logging
import os
import secrets
import time
from datetime import timedelta
from http.client import HTTPException, HTTPSConnection
from typing import Annotated

from fastapi import APIRouter, Depends, Request
from fastapi import HTTPException as HTTPError
from sqlalchemy import delete
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from . import schedule
from .access import engine
from .dialog import Dialog
from .models import TelegramDialog, TelegramUpdate
from .web import DB

router = APIRouter()
logger = logging.getLogger(__name__)


class InvalidUpdate(ValueError):
    pass


class DeliveryError(Exception):
    pass


class RecipientUnavailable(DeliveryError):
    pass


def call(method, payload):
    token = os.environ.get("TELEGRAM_BOT_TOKEN")
    if not token:
        raise DeliveryError
    connection = HTTPSConnection("api.telegram.org", timeout=35 if method == "getUpdates" else 10)
    try:
        connection.request(
            "POST",
            f"/bot{token}/{method}",
            json.dumps(payload),
            {"Content-Type": "application/json"},
        )
        response = connection.getresponse()
        data = json.loads(response.read())
        if method == "sendMessage" and response.status in (400, 403):
            raise RecipientUnavailable
        if response.status != 200 or not data.get("ok"):
            raise DeliveryError
        return data["result"]
    except (HTTPException, OSError, ValueError, KeyError, AttributeError):
        raise DeliveryError from None
    finally:
        connection.close()


def unpack(update):
    if (
        not isinstance(update, dict)
        or type(update.get("update_id")) is not int
        or not 0 <= update["update_id"] < 2**63
    ):
        raise InvalidUpdate
    query = update.get("callback_query")
    if query is not None:
        if (
            not isinstance(query, dict)
            or not isinstance(query.get("data"), str)
            or not query["data"]
            or not isinstance(query.get("id"), str)
        ):
            raise InvalidUpdate
        message = query.get("message")
        sender = query.get("from")
    else:
        message = update.get("message")
        sender = message.get("from") if isinstance(message, dict) else None
    if not isinstance(message, dict) or not isinstance(message.get("chat"), dict):
        raise InvalidUpdate
    chat = message["chat"]
    if not chat.get("type"):
        raise InvalidUpdate
    if chat.get("type") != "private":
        return None
    if (
        not isinstance(sender, dict)
        or type(sender.get("id")) is not int
        or not 0 < sender["id"] < 2**63
        or chat.get("id") != sender["id"]
    ):
        raise InvalidUpdate
    text = message.get("text", "") if not query else ""
    if not isinstance(text, str) or "\x00" in text:
        raise InvalidUpdate
    return sender["id"], text, query


def prepare(db, update_id, uid, text, key):
    # Строка диалога сериализует одновременные действия одного пользователя.
    current = schedule.now()
    expires = current + timedelta(days=1)
    db.execute(
        insert(TelegramDialog)
        .values(user_id=uid, state={}, expires_at=expires)
        .on_conflict_do_nothing()
    )
    dialog = db.get(TelegramDialog, uid, with_for_update=True, populate_existing=True)
    state = dialog.state if dialog.expires_at > current else {}
    first = db.scalar(
        insert(TelegramUpdate)
        .values(update_id=update_id)
        .on_conflict_do_nothing()
        .returning(TelegramUpdate.update_id)
    )
    if first is None:
        return state.get("pending") if state.get("pending_id") == update_id else None
    flow = Dialog(db, uid, state)
    reply = flow.receive(text, key)
    dialog.state = {**flow.state, "pending_id": update_id, "pending": reply}
    dialog.expires_at = expires
    return reply


def deliver(uid, reply):
    # Кнопки только под последней частью длинной анкеты.
    text = reply["text"]
    while len(text) > 2000:
        call("sendMessage", {"chat_id": uid, "text": text[:2000]})
        text = text[2000:]
    call("sendMessage", {**reply, "chat_id": uid, "text": text})


def handle(db, update):
    incoming = unpack(update)
    if incoming is None:
        return
    uid, text, query = incoming
    update_id = update["update_id"]
    with db.begin():
        reply = prepare(db, update_id, uid, text, query["data"] if query else None)
    if query:
        with contextlib.suppress(DeliveryError):
            call("answerCallbackQuery", {"callback_query_id": query["id"]})
    if reply:
        try:
            deliver(uid, reply)
        except RecipientUnavailable:
            logger.warning("Сообщение отклонено Telegram. Повтор не запланирован.")
        with db.begin():
            dialog = db.get(TelegramDialog, uid, with_for_update=True, populate_existing=True)
            if dialog and dialog.state.get("pending_id") == update_id:
                dialog.state = {
                    k: v for k, v in dialog.state.items() if k not in ("pending_id", "pending")
                }


async def verified(request: Request):
    expected = os.getenv("TELEGRAM_WEBHOOK_SECRET")
    supplied = request.headers.get("X-Telegram-Bot-Api-Secret-Token", "")
    if not expected or not secrets.compare_digest(expected.encode(), supplied.encode()):
        raise HTTPError(403)
    try:
        return await request.json()
    except ValueError:
        raise HTTPError(400) from None


@router.post("/telegram/webhook")
def webhook(db: DB, update: Annotated[object, Depends(verified)]):
    if not os.getenv("TELEGRAM_BOT_TOKEN"):
        raise HTTPError(503)
    try:
        handle(db, update)
    except InvalidUpdate:
        raise HTTPError(400) from None
    except (SQLAlchemyError, DeliveryError):
        # Повтор того же update_id повторит только неотправленный ответ.
        raise HTTPError(500) from None
    return {"ok": True}


def purge():
    with Session(engine) as db, db.begin():
        db.execute(delete(TelegramDialog).where(TelegramDialog.expires_at <= schedule.now()))


async def cleanup():
    while True:
        try:
            await asyncio.to_thread(purge)
        except SQLAlchemyError:
            logger.warning("Не удалось очистить истёкшие диалоги.")
        await asyncio.sleep(60)


@contextlib.asynccontextmanager
async def lifespan(app):
    task = asyncio.create_task(cleanup())
    try:
        yield
    finally:
        task.cancel()
        with contextlib.suppress(asyncio.CancelledError):
            await task


def poll():
    if not os.getenv("TELEGRAM_BOT_TOKEN"):
        raise SystemExit("Добавьте TELEGRAM_BOT_TOKEN в .env.")
    try:
        if call("getWebhookInfo", {}).get("url"):
            raise SystemExit("У бота уже настроен вебхук. Локальный опрос остановлен.")
        name = call("getMe", {})["username"]
    except DeliveryError:
        raise SystemExit("Проверьте токен и подключение к Telegram.") from None
    print(f"Бот @{name} запущен. Для остановки нажмите Ctrl+C.", flush=True)
    offset = None
    while True:
        try:
            purge()
            args = {"timeout": 20, "allowed_updates": ["message", "callback_query"]}
            if offset is not None:
                args["offset"] = offset
            for update in call("getUpdates", args):
                try:
                    with Session(engine) as db:
                        handle(db, update)
                except InvalidUpdate:
                    logger.warning("Пропущено неподдерживаемое обновление.")
                offset = update["update_id"] + 1
        except (DeliveryError, SQLAlchemyError):
            logger.warning("Ошибка обработки Telegram. Повтор через 5 секунд.")
            time.sleep(5)


if __name__ == "__main__":
    with contextlib.suppress(KeyboardInterrupt):
        poll()
