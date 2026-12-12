"""Правила записи. Транзакцией управляет вызывающий канал."""

import re
from datetime import UTC, datetime, timedelta

from sqlalchemy import select, update

from . import schedule
from .access import allowed
from .models import Audit, Booking, Client, Event, Reminder, Slot


def normalize(key, raw):
    text = raw.strip()
    if not text or "\x00" in text:
        raise ValueError("Введите непустой ответ.")
    if key == "phone":
        text = re.sub(r"[ ()-]", "", text)
        if not re.fullmatch(r"\+[0-9]{7,15}", text):
            raise ValueError("Укажите телефон с плюсом и кодом страны, от 7 до 15 цифр.")
    if key == "email" and not re.fullmatch(r"[^@\s]+@[^@\s.]+(?:\.[^@\s.]+)+", text):
        raise ValueError("Проверьте адрес электронной почты.")
    return text


def offset(start, minutes):
    try:
        return start - timedelta(minutes=minutes)
    except OverflowError:
        # Большие интервалы уходят за начало календаря.
        return datetime(1, 1, 1, tzinfo=UTC)


def may_cancel(row, slot, now):
    return row.status == "active" and now < slot.starts_at and now <= row.cancel_until


def card(db, uid, *, lock=False):
    query = select(Client).where(Client.telegram_user_id == uid)
    if lock:
        query = query.with_for_update().execution_options(populate_existing=True)
    return db.scalar(query)


def contacts(client, event):
    return {
        f["key"]: getattr(client, f["key"], None)
        for f in event.fields
        if f["key"] in schedule.CONTACTS
    }


def mine(db, uid):
    return db.execute(
        select(Booking, Slot, Event)
        .select_from(Booking)
        .join(Client)
        .join(Slot)
        .join(Event)
        .where(
            Client.telegram_user_id == uid,
            Booking.status == "active",
            Slot.starts_at > schedule.now(),
        )
        .order_by(Slot.starts_at, Booking.id)
    ).all()


def has_place(db, slot, current):
    return (
        slot.open
        and slot.starts_at > current
        and schedule.occupancy(db, [slot.id]).get(slot.id, 0) < slot.capacity
    )


def confirm(db, uid, draft):
    # Диалоги одного клиента сериализованы. Сначала событие, затем сеанс, как при правке дня.
    event = db.get(Event, draft["event"], with_for_update={"read": True}, populate_existing=True)
    slot = db.get(Slot, draft["slot"], with_for_update=True, populate_existing=True)
    client = card(db, uid, lock=True)
    current = schedule.now()
    if not slot or not event or slot.event_id != event.id:
        return "unavailable", None
    if client:
        prior = db.scalar(
            select(Booking).where(
                Booking.client_id == client.id,
                Booking.session_id == slot.id,
                Booking.status == "active",
            )
        )
        if prior:
            return "existing", prior
    if not has_place(db, slot, current):
        return "unavailable", None
    if event.settings_version != draft["version"] or contacts(client, event) != draft["original"]:
        return "changed", None

    if not client:
        client = Client(telegram_user_id=uid)
        db.add(client)
    return "created", create(db, client, event, slot, draft["values"], current)


def create(db, client, event, slot, values, current, request_key=None):
    """Вызывается только после блокировки сеанса и проверки свободного места."""
    answers = []
    for field in event.fields:
        key = field["key"]
        raw = values.get(key)
        if not raw and not field["required"]:
            continue
        value = normalize(key, raw or "")
        if key in schedule.CONTACTS:
            setattr(client, key, value)
        else:
            answers.append({"key": key, "label": field["label"], "value": value})
    db.flush()
    row = Booking(
        client_id=client.id,
        session_id=slot.id,
        source="web" if request_key else "telegram",
        request_key=request_key,
        cancel_until=offset(slot.starts_at, event.cancel_before_minutes),
        settings_version=event.settings_version,
        answers=answers,
    )
    db.add(row)
    db.flush()
    if client.telegram_user_id:
        plan_reminder(db, row, event, slot, current)
    return row


def plan_reminder(db, row, event, slot, current):
    if event.reminder_minutes:
        due = offset(slot.starts_at, event.reminder_minutes)
        if due >= current:
            db.add(
                Reminder(booking_id=row.id, assignment_version=row.assignment_version, due_at=due)
            )


def cancel(db, booking_id, assignment, *, uid=None, actor=None):
    if actor is None and uid is None:
        return "denied"
    if actor is not None and not allowed(actor, "bookings.cancel"):
        return "denied"
    query = select(Booking).join(Client).where(Booking.id == booking_id)
    if actor is None:
        query = query.where(Client.telegram_user_id == uid)
    sid = db.scalar(query.with_only_columns(Booking.session_id, maintain_column_froms=True))
    if sid is None:
        return "denied"
    slot = db.get(Slot, sid, with_for_update=True, populate_existing=True)
    row = db.scalar(query.with_for_update(of=Booking).execution_options(populate_existing=True))
    if not row:
        return "denied"
    if row.session_id != sid or row.assignment_version != assignment:
        return "moved"
    if row.status == "cancelled":
        return "cancelled"
    current = schedule.now()
    if (
        current >= slot.starts_at
        or row.status != "active"
        or (actor is None and not may_cancel(row, slot, current))
    ):
        return "late"
    row.status = "cancelled"
    skip_reminders(db, row)
    if actor:
        db.add(
            Audit(
                actor_id=actor.id,
                role=actor.role,
                action="booking.cancel",
                object_type="booking",
                object_id=row.id,
            )
        )
    return "cancelled"


def skip_reminders(db, row):
    db.execute(
        update(Reminder)
        .where(Reminder.booking_id == row.id, Reminder.state == "pending")
        .values(state="skipped")
    )
