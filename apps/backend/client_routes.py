from secrets import token_urlsafe

from fastapi import APIRouter, Request
from fastapi.responses import RedirectResponse
from sqlalchemy import func, select

from . import booking, clients, schedule
from .models import Booking, Client, Event, Slot
from .screens import deadline, stamp
from .web import DB, Form, Problem, authorize, csrf, page

router = APIRouter()
STATUSES = {
    "active": "Активна",
    "attended": "Посетил",
    "no_show": "Неявка",
    "cancelled": "Отменена",
}


def people(db):
    return db.scalars(
        select(Client).order_by(func.lower(Client.full_name).nulls_last(), Client.id)
    ).all()


def visits(db, cid=None, bid=None):
    query = (
        select(Booking, Client, Slot, Event)
        .select_from(Booking)
        .join(Client)
        .join(Slot)
        .join(Event)
    )
    if cid is not None:
        query = query.where(Booking.client_id == cid)
    if bid is not None:
        query = query.where(Booking.id == bid)
    return db.execute(query.order_by(Slot.starts_at, Booking.id)).all()


def render(request, user, template, **data):
    return page(
        request,
        template,
        user=user,
        csrf=csrf(request),
        statuses=STATUSES,
        zone=schedule.MSK,
        now=schedule.now(),
        stamp=stamp,
        **data,
    )


@router.get("/clients")
def directory(request: Request, db: DB):
    user = authorize(request, db, "clients.read")
    counts = dict(
        db.execute(select(Booking.client_id, func.count()).group_by(Booking.client_id)).all()
    )
    return render(request, user, "clients.html", people=people(db), counts=counts)


@router.get("/clients/{cid}")
def card(request: Request, db: DB, cid: int):
    user = authorize(request, db, "clients.read")
    client = clients.require(db.get(Client, clients.number(cid)))
    return render(request, user, "bookings.html", client=client, rows=visits(db, cid))


def terms(slot, event):
    return deadline(slot.starts_at, booking.offset(slot.starts_at, event.cancel_before_minutes))


@router.get("/bookings")
def journal(request: Request, db: DB):
    user = authorize(request, db, "clients.read")
    args = request.query_params
    if "move" in args:
        rows = visits(db, bid=clients.number(args["move"]))
        row, client, slot, event = clients.require(rows[0] if rows else None)
        if row.status != "active" or slot.starts_at <= schedule.now():
            raise Problem(409, "Эту запись уже нельзя перенести.")
        taken = set(
            db.scalars(
                select(Booking.session_id).where(
                    Booking.client_id == client.id, Booking.status == "active"
                )
            )
        )
        options = [(s, e, n) for s, e, n in schedule.free_slots(db, event.id) if s.id not in taken]
        return render(
            request,
            user,
            "booking-form.html",
            move=row,
            client=client,
            original=slot,
            event=event,
            options=options,
            terms=terms,
        )
    if "new" in args or "session_id" in args:
        options = schedule.free_slots(db)
        sid = clients.number(args["session_id"]) if args.get("session_id") else None
        selected = next(((s, e) for s, e, _ in options if s.id == sid), None)
        if sid and not selected:
            raise Problem(409, "Мест на это время больше нет. Выберите другой сеанс.")
        cid = args.get("client_id")
        client = clients.require(db.get(Client, clients.number(cid))) if cid else None
        return render(
            request,
            user,
            "booking-form.html",
            client=client,
            people=people(db),
            selected=selected,
            options=options,
            terms=terms,
            key=token_urlsafe(),
        )
    return render(request, user, "bookings.html", client=None, rows=visits(db))


def submit(request, db, form, action, operation, *args):
    with db.begin():
        user = authorize(request, db, action, form)
        try:
            operation(db, user, *(clients.number(n) for n in args), form)
        except ValueError as exc:
            raise Problem(400, str(exc)) from None
    return RedirectResponse(f"/clients/{args[0]}" if action == "clients.edit" else "/bookings", 303)


@router.post("/clients/{cid}")
def edit(request: Request, db: DB, cid: int, form: Form):
    return submit(request, db, form, "clients.edit", clients.edit, cid)


@router.post("/bookings")
def create(request: Request, db: DB, form: Form):
    return submit(request, db, form, "bookings.create", clients.manual)


@router.post("/bookings/{bid}/cancel")
def cancel(request: Request, db: DB, bid: int, form: Form):
    return submit(request, db, form, "bookings.cancel", clients.cancel, bid)


@router.post("/bookings/{bid}/move")
def move(request: Request, db: DB, bid: int, form: Form):
    return submit(request, db, form, "bookings.move", clients.move, bid)


@router.post("/bookings/{bid}/attendance")
def attendance(request: Request, db: DB, bid: int, form: Form):
    return submit(request, db, form, "bookings.attendance", clients.attendance, bid)
