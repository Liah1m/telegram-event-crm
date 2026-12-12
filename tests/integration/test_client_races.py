from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
from threading import Barrier

from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from apps.backend import booking, clients, schedule
from apps.backend.access import engine
from apps.backend.models import Account, Audit, Booking, Client, Event, Slot
from apps.backend.web import Problem


def race(fn):
    ready = Barrier(2)

    def run(index):
        try:
            with Session(engine) as db, db.begin():
                ready.wait(timeout=5)
                return fn(db, index)
        except Problem as exc:
            assert exc.status == 409
            return False

    with ThreadPoolExecutor(max_workers=2) as pool:
        return sorted(pool.map(run, [0, 1]))


def test_last_place_and_parallel_moves():
    with Session(engine) as db, db.begin():
        user = Account(login="race", role="employee", password_hash="disabled")
        event = Event(name="Группа", fields=[], cancel_before_minutes=5)
        db.add_all([user, event])
        db.flush()
        uid, eid = user.id, event.id
        slots = [
            Slot(event_id=eid, capacity=1, starts_at=schedule.now() + timedelta(days=i))
            for i in [1, 2, 3]
        ]
        db.add_all(slots)
        db.flush()
        a, b, c = [s.id for s in slots]

    def book(db, index):
        if index:
            return (
                booking.confirm(
                    db, 504, {"event": eid, "slot": a, "version": 1, "values": {}, "original": {}}
                )[0]
                == "created"
            )
        return bool(
            clients.manual(
                db,
                db.get(Account, uid),
                {"session_id": a, "settings_version": 1, "request_key": "one"},
            )
        )

    def repeat(db, index):
        return clients.manual(
            db, db.get(Account, uid), {"session_id": b, "settings_version": 1, "request_key": "two"}
        ).id

    def move(db, index):
        clients.move(
            db, db.get(Account, uid), ids[index], {"session_id": c, "assignment_version": 1}
        )
        return True

    assert race(book) == [False, True]
    first, second = race(repeat)
    assert first == second
    with Session(engine) as db:
        ids = db.scalars(select(Booking.id).where(Booking.session_id.in_([a, b]))).all()
        assert len(ids) == 2
    assert race(move) == [False, True]
    with Session(engine) as db, db.begin():
        assert schedule.occupancy(db, [c]) == {c: 1}
        people = db.scalars(select(Booking.client_id).where(Booking.id.in_(ids))).all()
        db.execute(delete(Audit).where(Audit.actor_id == uid))
        db.execute(delete(Booking).where(Booking.id.in_(ids)))
        db.execute(delete(Client).where(Client.id.in_(people)))
        db.execute(delete(Slot).where(Slot.event_id == eid))
        db.delete(db.get(Event, eid))
        db.delete(db.get(Account, uid))
