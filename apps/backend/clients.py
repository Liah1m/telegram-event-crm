"""Операции команды. Вызывающий маршрут отвечает за авторизацию и транзакцию."""

from sqlalchemy import func, select

from . import booking, schedule
from .models import Audit, Booking, Client, Event, Slot
from .web import Problem, digest


def number(raw):
    try:
        return schedule.number(raw)
    except schedule.InvalidInput:
        raise Problem(400, "Проверьте номер и версию выбранного объекта.") from None


def require(row):
    if row is None:
        raise Problem(404, "Объект не найден.")
    return row


def log(db, user, action, row, **extra):
    db.add(
        Audit(
            actor_id=user.id,
            role=user.role,
            action=action,
            object_type="client" if isinstance(row, Client) else "booking",
            object_id=row.id,
            **extra,
        )
    )


def edit(db, user, cid, form):
    client = require(db.get(Client, number(cid), with_for_update=True))
    for k in schedule.CONTACTS:
        if k in form:
            setattr(client, k, booking.normalize(k, form[k]) if form[k].strip() else None)
    if db.is_modified(client):
        log(db, user, "client.edit", client)


def locked_event(db, sid, form):
    eid = require(db.scalar(select(Slot.event_id).where(Slot.id == sid)))
    event = require(db.get(Event, eid, with_for_update={"read": True}, populate_existing=True))
    if number(form.get("settings_version")) != event.settings_version:
        raise Problem(409, "Условия события изменились. Обновите страницу.")
    return event


def check_place(db, slot, client_id, current):
    if not booking.has_place(db, slot, current):
        raise Problem(409, "Сеанс недоступен. Выберите другое время.")
    if client_id and db.scalar(
        select(Booking.id).where(
            Booking.session_id == slot.id,
            Booking.client_id == client_id,
            Booking.status == "active",
        )
    ):
        raise Problem(409, "Клиент уже записан на этот сеанс.")


def manual(db, user, form):
    key = form.get("request_key", "").strip()
    if not key or len(key) > 128:
        raise Problem(400, "Откройте новую форму записи.")
    fingerprint = digest(f"{user.id}:{key}")
    # Две одновременные отправки одной формы должны вернуть одну и ту же запись.
    db.scalar(select(func.pg_advisory_xact_lock(int(fingerprint[:15], 16))))
    previous = db.scalar(select(Booking).where(Booking.request_key == fingerprint))
    if previous:
        return previous
    sid = number(form.get("session_id"))
    event = locked_event(db, sid, form)
    slot = require(db.get(Slot, sid, with_for_update=True, populate_existing=True))
    cid = form.get("client_id")
    client = require(db.get(Client, number(cid), with_for_update=True)) if cid else Client()
    current = schedule.now()
    check_place(db, slot, client.id, current)
    values = booking.contacts(client, event)
    original = values.copy()
    for field in event.fields:
        k = field["key"]
        if k in form:
            values[k] = form[k].strip()
    if not cid:
        db.add(client)
    row = booking.create(db, client, event, slot, values, current, fingerprint)
    if not cid:
        log(db, user, "client.create", client)
    elif original != booking.contacts(client, event):
        log(db, user, "client.edit", client)
    log(db, user, "booking.create", row)
    return row


def move(db, user, bid, form):
    target = number(form.get("session_id"))
    version = number(form.get("assignment_version"))
    source = require(db.scalar(select(Booking.session_id).where(Booking.id == bid)))
    if source == target:
        raise Problem(409, "Выберите другой сеанс.")
    if "settings_version" in form:
        event = locked_event(db, source, form)
    else:
        eid = require(db.scalar(select(Slot.event_id).where(Slot.id == source)))
        event = require(db.get(Event, eid, with_for_update={"read": True}))
    if db.scalar(select(Slot.event_id).where(Slot.id == target)) != event.id:
        raise Problem(409, "Выберите сеанс того же события.")
    slots = {
        s.id: s
        for s in db.scalars(
            select(Slot)
            .where(Slot.id.in_([source, target]))
            .order_by(Slot.id)
            .with_for_update()
            .execution_options(populate_existing=True)
        )
    }
    row = require(db.get(Booking, bid, with_for_update=True, populate_existing=True))
    current = schedule.now()
    if (
        row.session_id != source
        or row.assignment_version != version
        or row.status != "active"
        or slots[source].starts_at <= current
    ):
        raise Problem(409, "Запись изменилась или сеанс уже начался.")
    slot = slots[target]
    check_place(db, slot, row.client_id, current)
    booking.skip_reminders(db, row)
    row.session_id = target
    row.assignment_version += 1
    row.cancel_until = booking.offset(slot.starts_at, event.cancel_before_minutes)
    if db.get(Client, row.client_id).telegram_user_id:
        booking.plan_reminder(db, row, event, slot, current)
    log(db, user, "booking.move", row, from_session_id=source, to_session_id=target)


def attendance(db, user, bid, form):
    status = form.get("status")
    if status not in ("attended", "no_show"):
        raise Problem(400, "Выберите отметку посещения.")
    row = require(db.get(Booking, bid, with_for_update=True))
    if row.status == "cancelled" or db.get(Slot, row.session_id).starts_at > schedule.now():
        raise Problem(409, "Отметка доступна с начала сеанса для неотменённой записи.")
    if row.status != status:
        row.status = status
        booking.skip_reminders(db, row)
        log(db, user, "booking." + status, row)


def cancel(db, user, bid, form):
    version = (
        number(form["assignment_version"])
        if "assignment_version" in form
        else require(db.scalar(select(Booking.assignment_version).where(Booking.id == bid)))
    )
    result = booking.cancel(db, bid, version, actor=user)
    if result == "denied":
        raise Problem(404, "Запись не найдена.")
    if result != "cancelled":
        raise Problem(409, "Запись перенесена или сеанс уже начался. Обновите список.")
