"""Общая неделя расписания и записей по московскому времени."""

from collections import defaultdict
from datetime import date, datetime, time, timedelta

from sqlalchemy import func, select

from . import schedule as rules
from .models import Booking, Client, Event, Slot
from .web import Problem

WEEKDAYS = ("Пн", "Вт", "Ср", "Чт", "Пт", "Сб", "Вс")
MONTHS = (
    "Январь",
    "Февраль",
    "Март",
    "Апрель",
    "Май",
    "Июнь",
    "Июль",
    "Август",
    "Сентябрь",
    "Октябрь",
    "Ноябрь",
    "Декабрь",
)


def parse_date(value):
    try:
        day = date.fromisoformat(value)
        if not 2 <= day.year <= 9998:
            raise ValueError
        return day
    except (TypeError, ValueError):
        raise rules.InvalidInput("Укажите корректную дату.") from None


def group_slots(week, rows, counts, current):
    grid = {d.isoformat(): [] for d in week}
    for row in rows:
        at = row.starts_at.astimezone(rules.MSK)
        grid[at.date().isoformat()].append(
            {
                "id": row.id,
                "time": at.strftime("%H:%M"),
                "capacity": row.capacity,
                "open": row.open,
                "past": at <= current,
                "used": counts.get(row.id, 0),
            }
        )
    return grid


def week_context(db, event_id, day, *, with_clients=False):
    current = rules.now()
    try:
        selected = parse_date(day) if day else current.date()
    except ValueError as exc:
        raise Problem(400, str(exc)) from exc
    week = rules.period_days(selected, "week")
    events = db.scalars(select(Event).order_by(Event.id)).all()
    event = (
        next((x for x in events if x.id == event_id), None)
        if event_id is not None
        else (events[0] if events else None)
    )
    if event_id is not None and not event:
        raise Problem(404, "Событие не найдено.")
    rows = []
    participants = defaultdict(list)
    counts = {}
    if event:
        start = datetime.combine(week[0], time.min, rules.MSK)
        rows = db.scalars(
            select(Slot)
            .where(
                Slot.event_id == event.id,
                Slot.starts_at >= start,
                Slot.starts_at < start + timedelta(days=7),
            )
            .order_by(Slot.starts_at)
        ).all()
    if rows:
        ids = [row.id for row in rows]
        if with_clients:
            for booking, client in db.execute(
                select(Booking, Client)
                .join(Client)
                .where(Booking.session_id.in_(ids))
                .order_by(Booking.id)
            ):
                participants[booking.session_id].append((booking, client))
            counts = {
                sid: sum(b.status != "cancelled" for b, _ in entries)
                for sid, entries in participants.items()
            }
        else:
            counts = dict(
                db.execute(
                    select(Booking.session_id, func.count())
                    .where(Booking.session_id.in_(ids), Booking.status != "cancelled")
                    .group_by(Booking.session_id)
                ).all()
            )
    context = {
        "event": event,
        "events": events,
        "selected": selected,
        "week": week,
        "weekdays": WEEKDAYS,
        "months": MONTHS,
        "today": current.date(),
        "before": selected - timedelta(days=7),
        "after": selected + timedelta(days=7),
        "grid": group_slots(week, rows, counts, current),
    }
    if with_clients:
        context.update(participants=participants, slots={row.id: row for row in rows})
    return context
