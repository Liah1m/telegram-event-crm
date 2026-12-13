"""Однократная доставка напоминаний из общей очереди PostgreSQL."""

import asyncio
import logging

from sqlalchemy import select
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from . import schedule, telegram
from .access import engine
from .models import Booking, Client, Event, Reminder, Slot
from .screens import safe, stamp

logger = logging.getLogger(__name__)


def claim(db):
    job = db.scalar(
        select(Reminder)
        .where(Reminder.state == "pending", Reminder.due_at <= schedule.now())
        .order_by(Reminder.due_at, Reminder.booking_id, Reminder.assignment_version)
        .limit(1)
        .with_for_update(skip_locked=True)
    )
    if job is None:
        return None
    job.state = "sending"
    return job.booking_id, job.assignment_version


def notify(uid, name, start):
    try:
        telegram.call(
            "sendMessage",
            {
                "chat_id": uid,
                "text": f"🔔 Напоминание о записи\n\n<b>{safe(name)}</b>\n{stamp(start)}",
                "parse_mode": "HTML",
                "link_preview_options": {"is_disabled": True},
            },
        )
    except telegram.RequestRejected:
        return "failed"
    except telegram.DeliveryError:
        return "unknown"
    return "sent"


def deliver(db, key):
    # Перенос и отмена тоже блокируют запись перед изменением задания.
    row = db.get(Booking, key[0], with_for_update=True, populate_existing=True)
    job = db.get(Reminder, key, with_for_update=True, populate_existing=True)
    if not job or job.state != "sending":
        return
    if not row or row.status != "active" or row.assignment_version != key[1]:
        job.state = "skipped"
        return
    slot = db.get(Slot, row.session_id)
    uid = db.get(Client, row.client_id).telegram_user_id
    event = db.get(Event, slot.event_id)
    if not uid or slot.starts_at <= schedule.now():
        job.state = "skipped"
        return
    job.state = notify(uid, event.name, slot.starts_at)
    if job.state in ("failed", "unknown"):
        logger.warning("Результат отправки напоминания — %s. Автоповтора нет.", job.state)


def process_one():
    with Session(engine) as db:
        with db.begin():
            key = claim(db)
        if key is None:
            return False
        # При обрыве после HTTP-запроса задание уже не вернётся в pending.
        with db.begin():
            deliver(db, key)
        return True


async def run(stop):
    while not stop.is_set():
        try:
            if await asyncio.to_thread(process_one):
                continue
        except SQLAlchemyError:
            logger.warning("Не удалось обработать очередь напоминаний.")
        try:
            await asyncio.wait_for(stop.wait(), timeout=2)
        except TimeoutError:
            pass
