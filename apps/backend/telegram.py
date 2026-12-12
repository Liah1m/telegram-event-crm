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


class EditUnavailable(DeliveryError):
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
        if method == "editMessageText" and response.status == 400:
            error = data.get("description", "").lower()
            if "message is not modified" in error:
                return
            if any(
                reason in error
                for reason in (
                    "message to edit not found",
                    "message can't be edited",
                    "message_id_invalid",
                    "message identifier is not specified",
                )
            ):
                raise EditUnavailable
        if method in ("sendMessage", "editMessageText") and response.status in (400, 403):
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


STALE = "Кнопка уже не действует. Используйте текущий экран или /start."


def prepare(db, update_id, uid, text, query):
    # Строка диалога сериализует одновременные действия одного пользователя.
    current = schedule.now()
    expires = current + timedelta(days=1)
    db.execute(
        insert(TelegramDialog)
        .values(user_id=uid, state={}, expires_at=expires)
        .on_conflict_do_nothing()
    )
    dialog = db.get(TelegramDialog, uid, with_for_update=True, populate_existing=True)
    state = dialog.state if dialog.expires_at > current and dialog.state.get("ui") == 4 else {}
    first = db.scalar(
        insert(TelegramUpdate)
        .values(update_id=update_id)
        .on_conflict_do_nothing()
        .returning(TelegramUpdate.update_id)
    )
    if first is None:
        return state.get("pending_id") == update_id, None
    message_id = state.get("message_id")
    key = query["data"] if query else None
    if query and (not message_id or query["message"].get("message_id") != message_id):
        return False, STALE
    flow = Dialog(db, uid, state)
    reply = flow.receive(text, key)
    if reply is None:
        return False, flow.repeated_status() if key == state.get("last_key") else STALE
    dialog.state = {
        **flow.state,
        "ui": 4,
        "message_id": message_id,
        "pending_id": update_id,
        "pending": reply,
    }
    dialog.expires_at = expires
    return True, None


def deliver(uid, reply, message_id):
    payload = {**reply, "chat_id": uid}
    if message_id:
        try:
            call("editMessageText", {**payload, "message_id": message_id})
            return message_id
        except EditUnavailable:
            pass
    return call("sendMessage", payload)["message_id"]


def handle(db, update):
    incoming = unpack(update)
    if incoming is None:
        return
    uid, text, query = incoming
    update_id = update["update_id"]
    with db.begin():
        pending, toast = prepare(db, update_id, uid, text, query)
    if query:
        with contextlib.suppress(DeliveryError):
            payload = {"callback_query_id": query["id"]}
            if toast:
                payload["text"] = toast
            call("answerCallbackQuery", payload)
    if not pending:
        return
    # Запись уже зафиксирована. Сериализуем только доставку в конкретный диалог.
    with db.begin():
        dialog = db.get(TelegramDialog, uid, with_for_update=True, populate_existing=True)
        if not dialog or dialog.state.get("pending_id") != update_id:
            return
        state = dict(dialog.state)
        reply = state.pop("pending")
        state.pop("pending_id")
        try:
            state["message_id"] = deliver(uid, reply, state["message_id"])
        except RecipientUnavailable:
            logger.warning("Сообщение отклонено Telegram. Повтор не запланирован.")
        dialog.state = state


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
