import json
from datetime import date, datetime, time, timedelta
from urllib.parse import urlencode

from fastapi import APIRouter, Request
from fastapi.responses import RedirectResponse
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError

from . import schedule as rules
from .models import Audit, Booking, Client, Event, Slot
from .web import DB, Form, Problem, authorize, csrf, page

router = APIRouter()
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


def result(event, day, **params):
    return RedirectResponse(
        "/schedule?" + urlencode({"event_id": event.id, "day": day.isoformat(), **params}), 303
    )


def audit(db, user, action, event):
    db.add(
        Audit(
            actor_id=user.id, role=user.role, action=action, object_type="event", object_id=event.id
        )
    )


@router.get("/schedule")
def schedule(request: Request, db: DB, event_id: int | None = None, day: str | None = None):
    user = authorize(request, db, "schedule.read")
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
    grid = {d.isoformat(): [] for d in week}
    participants = {}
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
            people = db.execute(
                select(Booking, Client)
                .join(Client)
                .where(Booking.session_id.in_([s.id for s in rows]), Booking.status != "cancelled")
                .order_by(Booking.id)
            )
            for booking, client in people:
                participants.setdefault(booking.session_id, []).append((booking, client))
        for row in rows:
            at = row.starts_at.astimezone(rules.MSK)
            grid[at.date().isoformat()].append(
                {
                    "id": row.id,
                    "time": at.strftime("%H:%M"),
                    "capacity": row.capacity,
                    "open": row.open,
                    "past": at <= current,
                    "used": len(participants.get(row.id, ())),
                }
            )
    summary = []
    query = request.query_params
    if query.get("period") in ("week", "month"):
        codes = query.get("outcomes", "")
        days = rules.period_days(selected, query["period"])
        messages = {"a": "добавлено", "p": "сегодня или в прошлом", "s": "уже настроено"}
        if len(codes) == len(days) and all(c in messages for c in codes):
            summary = [(d, messages[c]) for d, c in zip(days, codes)]
    return page(
        request,
        "schedule.html",
        user=user,
        csrf=csrf(request),
        event=event,
        events=events,
        selected=selected,
        week=week,
        weekdays=WEEKDAYS,
        months=MONTHS,
        today=current.date(),
        before=selected - timedelta(days=7),
        after=selected + timedelta(days=7),
        grid=grid,
        participants=participants,
        contacts=rules.CONTACTS,
        summary=summary,
        added=query.get("added", ""),
    )


def items(form, key):
    try:
        value = json.loads(form[key])
    except (KeyError, ValueError, RecursionError):
        raise rules.InvalidInput("Проверьте данные формы.") from None
    if not isinstance(value, list):
        raise rules.InvalidInput("Проверьте список значений.")
    return value


def change(db, user, form, action, event_id=None, slot_id=None):
    selected = parse_date(form.get("day") or rules.now().date().isoformat())
    if action == "create":
        event = Event(name=rules.label(form.get("name")))
        db.add(event)
    else:
        if action == "close":
            event_id = db.scalar(select(Slot.event_id).where(Slot.id == rules.number(slot_id)))
            if event_id is None:
                raise LookupError
        event = rules.lock_event(db, rules.number(event_id), form.get("revision"))
    params = {}
    if action in ("create", "settings"):
        rules.settings(
            event,
            items(form, "fields"),
            form.get("cancel_before_minutes"),
            form.get("reminder_minutes"),
        )
        if action == "settings":
            event.settings_version += 1
    elif action == "sessions":
        at = rules.starts(selected, form.get("time"))
        cap = rules.number(form.get("capacity"))
        if at <= rules.now():
            raise rules.InvalidInput("Выберите время в будущем.")
        db.add(Slot(event_id=event.id, starts_at=at, capacity=cap))
    elif action == "close":
        slot = db.get(Slot, slot_id, with_for_update=True)
        if slot.starts_at <= rules.now():
            raise rules.Conflict("Сеанс уже начался.")
        selected = slot.starts_at.astimezone(rules.MSK).date()
        slot.open = False
    elif action == "days":
        changes = {}
        for row in items(form, "days"):
            if not isinstance(row, dict):
                raise rules.InvalidInput("Проверьте дату.")
            day = parse_date(row.get("date"))
            if day in changes:
                raise rules.InvalidInput("Дата повторяется.")
            changes[day] = row.get("slots")
        rules.replace_days(db, event, changes)
        selected = min(changes)
    elif action == "fill":
        template = items(form, "slots")
        if not template:
            raise rules.InvalidInput("Добавьте хотя бы одно время.")
        period = form.get("period")
        dates = rules.period_days(selected, period)
        outcomes = rules.replace_days(db, event, dict.fromkeys(dates, template), fill=True)
        codes = {"добавлено": "a", "сегодня или в прошлом": "p", "уже настроено": "s"}
        flags = "".join(codes[value] for value in outcomes.values())
        params = {"period": period, "outcomes": flags, "added": flags.count("a") * len(template)}
        if "a" not in flags:
            return result(event, selected, **params)
    if action != "create":
        event.revision += 1
    db.flush()
    audit(db, user, "schedule." + action, event)
    response = result(event, selected, **params)
    db.commit()
    return response


def save(request, db, form, action, **ids):
    permission = "events.manage" if action in ("create", "settings") else "schedule.manage"
    user = authorize(request, db, permission, form)
    try:
        return change(db, user, form, action, **ids)
    except rules.Conflict as exc:
        raise Problem(409, str(exc)) from exc
    except ValueError as exc:
        raise Problem(400, str(exc)) from exc
    except LookupError as exc:
        raise Problem(404, "Событие или сеанс не найден.") from exc
    except IntegrityError as exc:
        if exc.orig.sqlstate != "23505":
            raise
        raise Problem(409, "Это время уже есть в расписании. Обновите страницу.") from exc


@router.post("/events")
def create(request: Request, db: DB, form: Form):
    return save(request, db, form, "create")


@router.post("/sessions/{slot_id}/close")
def close(request: Request, db: DB, form: Form, slot_id: int):
    return save(request, db, form, "close", slot_id=slot_id)


@router.post("/events/{event_id}/{action}")
def edit(request: Request, db: DB, form: Form, event_id: int, action: str):
    if action not in ("settings", "sessions", "days", "fill"):
        raise Problem(404, "Действие не найдено.")
    return save(request, db, form, action, event_id=event_id)
