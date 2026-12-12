"""Правила общего расписания и чтение доступности для двух каналов."""

import calendar
import re
from datetime import date, datetime, time, timedelta
from uuid import uuid4
from zoneinfo import ZoneInfo

from sqlalchemy import func, select

from .models import Booking, Event, Slot

MSK = ZoneInfo("Europe/Moscow")
CONTACTS = {"full_name": "ФИО", "phone": "Телефон", "email": "Электронная почта"}


class InvalidInput(ValueError):
    pass


class Conflict(Exception):
    pass


def now():
    return datetime.now(MSK)


def period_days(day: date, period: str):
    if period == "month":
        start = day.replace(day=1)
        count = calendar.monthrange(day.year, day.month)[1]
    elif period == "week":
        start = day - timedelta(days=day.weekday())
        count = 7
    else:
        raise InvalidInput("Выберите неделю или месяц.")
    return [start + timedelta(days=n) for n in range(count)]


def number(value, minimum=1):
    if (
        isinstance(value, bool)
        or not re.fullmatch(r"[0-9]{1,10}", str(value))
        or not minimum <= int(value) <= 2147483647
    ):
        raise InvalidInput(f"Введите целое число от {minimum}.")
    return int(value)


def label(value):
    if not isinstance(value, str) or not value.strip() or "\x00" in value:
        raise InvalidInput("Заполните название события и подписи вопросов.")
    return value.strip()


def settings(event, fields, cancel, reminder):
    if not isinstance(fields, list):
        raise InvalidInput("Проверьте анкету.")
    valid = set(CONTACTS) | {f["key"] for f in event.fields or []}
    result = {}
    for field in fields:
        if not isinstance(field, dict) or not isinstance(field.get("required"), bool):
            raise InvalidInput("Проверьте обязательность полей.")
        key = field.get("key")
        if key is None:
            key = uuid4().hex
        elif not isinstance(key, str) or key not in valid or key in result:
            raise InvalidInput("Проверьте ключи вопросов.")
        title = CONTACTS.get(key) or label(field.get("label"))
        result[key] = {"key": key, "label": title, "required": field["required"]}
    event.fields = list(result.values())
    event.cancel_before_minutes = number(cancel, 0)
    event.reminder_minutes = None if reminder in (None, "") else number(reminder)


def starts(day, clock):
    if not isinstance(clock, str) or not re.fullmatch(r"(?:[01]\d|2[0-3]):[0-5]\d", clock):
        raise InvalidInput("Укажите часы и минуты.")
    return datetime.combine(day, time.fromisoformat(clock), MSK)


def occupancy(db, ids):
    if not ids:
        return {}
    return dict(
        db.execute(
            select(Booking.session_id, func.count())
            .where(Booking.session_id.in_(ids), Booking.status != "cancelled")
            .group_by(Booking.session_id)
        ).all()
    )


def free_slots(db, event_id=None):
    query = select(Slot, Event).join(Event).where(Slot.open, Slot.starts_at > now())
    if event_id is not None:
        query = query.where(Event.id == event_id)
    rows = db.execute(query.order_by(Event.id, Slot.starts_at)).all()
    counts = occupancy(db, [slot.id for slot, _ in rows])
    return [
        (s, e, s.capacity - counts.get(s.id, 0))
        for s, e in rows
        if s.capacity > counts.get(s.id, 0)
    ]


def available(db, event_id):
    return [slot for slot, _, _ in free_slots(db, event_id)]


def lock_event(db, event_id, revision):
    event = db.get(Event, event_id, with_for_update=True, populate_existing=True)
    if not event:
        raise LookupError
    if number(revision) != event.revision:
        raise Conflict("Расписание изменилось. Обновите страницу и повторите правку.")
    return event


def locked_slots(db, event_id, days):
    start = datetime.combine(min(days), time.min, MSK)
    end = datetime.combine(max(days) + timedelta(days=1), time.min, MSK)
    return db.scalars(
        select(Slot)
        .where(Slot.event_id == event_id, Slot.starts_at >= start, Slot.starts_at < end)
        .order_by(Slot.id)
        .with_for_update()
        .execution_options(populate_existing=True)
    ).all()


def validate_template(day, entries):
    seen = set()
    for item in entries:
        if not isinstance(item, dict) or item.get("open", True) is not True:
            raise InvalidInput("В шаблоне допустимы только открытые сеансы.")
        clock = starts(day, item.get("time")).time()
        number(item.get("capacity"))
        if clock in seen:
            raise Conflict("Одно время указано дважды.")
        seen.add(clock)


def replace_days(db, event, changes, *, fill=False):
    if not changes or (not fill and len({day.isocalendar()[:2] for day in changes}) != 1):
        raise InvalidInput("Выберите даты одной недели.")
    if fill:
        validate_template(*next(iter(changes.items())))
    existing = locked_slots(db, event.id, changes)
    counts = occupancy(db, [s.id for s in existing])
    current = now()
    outcomes = {}
    for day, entries in changes.items():
        slots = {
            s.starts_at.astimezone(MSK): s
            for s in existing
            if s.starts_at.astimezone(MSK).date() == day
        }
        if fill and day <= current.date():
            outcomes[day] = "сегодня или в прошлом"
            continue
        if fill and slots:
            outcomes[day] = "уже настроено"
            continue
        if day < current.date() or not isinstance(entries, list):
            raise InvalidInput("Прошедшие даты менять нельзя.")
        seen = set()
        for item in entries:
            if not isinstance(item, dict) or not isinstance(item.get("open", True), bool):
                raise InvalidInput("Некорректный сеанс.")
            at = starts(day, item.get("time"))
            if at in seen:
                raise Conflict("Одно время указано дважды.")
            seen.add(at)
            if at <= current:
                raise InvalidInput("Начало должно быть в будущем.")
            capacity = number(item.get("capacity"))
            slot = slots.get(at)
            if slot is None:
                slot = Slot(event_id=event.id, starts_at=at)
                db.add(slot)
            if capacity < counts.get(slot.id, 0):
                raise Conflict("Лимит меньше числа записанных клиентов.")
            slot.capacity = capacity
            slot.open = item.get("open", True)
        for at, slot in slots.items():
            if at > current and at not in seen:
                if counts.get(slot.id, 0):
                    raise Conflict(
                        "У сеанса есть записи. Оставьте его в списке или закройте приём."
                    )
                slot.open = False
        outcomes[day] = "добавлено"
    return outcomes
