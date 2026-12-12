from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
from threading import Barrier

from sqlalchemy import select
from sqlalchemy.orm import Session

from apps.backend import booking, schedule
from apps.backend.access import engine
from apps.backend.models import Booking, Client, Event, Reminder, Slot


def test_last_place():
    with Session(engine) as db, db.begin():
        event = Event(
            name="Последнее место", fields=[], cancel_before_minutes=10, reminder_minutes=30
        )
        db.add(event)
        db.flush()
        slot = Slot(event_id=event.id, starts_at=schedule.now() + timedelta(days=1), capacity=1)
        db.add(slot)
        db.flush()
        draft = {"event": event.id, "slot": slot.id, "version": 1, "values": {}, "original": {}}
    ready = Barrier(2)

    def take(uid):
        with Session(engine) as db, db.begin():
            ready.wait(timeout=5)
            state, row = booking.confirm(db, uid, draft)
            return state, uid, row.id if row else None

    with ThreadPoolExecutor(max_workers=2) as pool:
        first, second = sorted(pool.map(take, [701, 702]))
    assert first[0] == "created" and second[0] == "unavailable"
    _, uid, bid = first
    with Session(engine) as db, db.begin():
        assert booking.card(db, second[1]) is None
        assert booking.confirm(db, uid, draft)[0] == "existing"
        assert booking.mine(db, uid)[0][0].id == bid
        assert booking.cancel(db, bid, 1, uid=second[1]) == "denied"
        assert booking.cancel(db, bid, 2, uid=uid) == "moved"
        assert db.get(Booking, bid).status == "active"
        assert booking.cancel(db, bid, 1, uid=uid) == "cancelled"
        assert booking.cancel(db, bid, 1, uid=uid) == "cancelled"
        assert db.get(Reminder, (bid, 1)).state == "skipped"
        assert len(schedule.free_slots(db, draft["event"])) == 1
        db.delete(db.get(Reminder, (bid, 1)))
        db.flush()
        db.delete(db.get(Booking, bid))
        db.flush()
        db.delete(db.get(Slot, draft["slot"]))
        db.delete(db.scalar(select(Client).where(Client.telegram_user_id == uid)))
        db.flush()
        db.delete(db.get(Event, draft["event"]))
