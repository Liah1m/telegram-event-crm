from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta
from threading import Barrier
from threading import Event as Signal
from types import SimpleNamespace
from unittest.mock import Mock

import pytest
from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from apps.backend import booking, clients, reminders, schedule, telegram
from apps.backend.access import engine
from apps.backend.models import Account, Audit, Booking, Client, Event, Reminder, Slot

from .helpers import browser


@pytest.fixture
def visit(monkeypatch):
    due = datetime(2031, 3, 10, 14, tzinfo=schedule.MSK)
    data = SimpleNamespace(now=due, due=due, send=Mock())
    monkeypatch.setattr(telegram, "call", data.send)
    monkeypatch.setattr(schedule, "now", lambda: data.now)
    with Session(engine) as db, db.begin():
        event = Event(
            name="Студия <А>",
            fields=[{"key": "level", "label": "Опыт", "required": True}],
            cancel_before_minutes=0,
            reminder_minutes=60,
        )
        user = Account(login="reminders", role="employee", password_hash="disabled")
        db.add_all([event, user])
        db.flush()
        slots = [
            Slot(event_id=event.id, starts_at=due + timedelta(hours=i), capacity=3) for i in [1, 3]
        ]
        db.add_all(slots)
        db.flush()
        data.actor = user.id
        data.eid = event.id
        data.target = slots[1].id
        data.draft = {
            "event": event.id,
            "slot": slots[0].id,
            "version": 1,
            "values": {"level": "Скрытый ответ"},
            "original": {},
        }
        result, row = booking.confirm(db, 901, data.draft)
        assert result == "created"
        data.bid = row.id
        data.cid = row.client_id
    try:
        yield data
    finally:
        with Session(engine) as db, db.begin():
            ids = select(Slot.id).where(Slot.event_id == data.eid)
            rows = db.scalars(select(Booking).where(Booking.session_id.in_(ids))).all()
            db.execute(delete(Audit).where(Audit.actor_id == data.actor))
            db.execute(delete(Reminder).where(Reminder.booking_id.in_([r.id for r in rows])))
            db.execute(delete(Booking).where(Booking.session_id.in_(ids)))
            db.execute(delete(Client).where(Client.id.in_([r.client_id for r in rows])))
            db.execute(delete(Slot).where(Slot.event_id == data.eid))
            db.delete(db.get(Event, data.eid))
            db.delete(db.get(Account, data.actor))


def state(data, version=1):
    with Session(engine) as db:
        return db.get(Reminder, (data.bid, version)).state


def test_time_and_concurrent_workers(visit):
    visit.now -= timedelta(seconds=1)
    assert not reminders.process_one()
    visit.send.assert_not_called()
    visit.now = visit.due
    ready = Barrier(2)

    def worker(_):
        ready.wait(timeout=5)
        return reminders.process_one()

    with ThreadPoolExecutor(max_workers=2) as pool:
        assert sorted(pool.map(worker, range(2))) == [False, True]
    assert not reminders.process_one()
    assert state(visit) == "sent"
    visit.send.assert_called_once()
    method, payload = visit.send.call_args.args
    assert method == "sendMessage" and payload["chat_id"] == 901
    assert "Студия &lt;А&gt;" in payload["text"]
    assert "10 марта 2031 в 15:00 МСК" in payload["text"]
    assert "Скрытый" not in str(payload)
    assert "reply_markup" not in payload


@pytest.mark.parametrize("disabled", [True, False])
def test_no_job(visit, disabled):
    visit.now += timedelta(seconds=1)
    with Session(engine) as db, db.begin():
        if disabled:
            db.get(Event, visit.eid).reminder_minutes = None
            visit.draft["slot"] = visit.target
        _, row = booking.confirm(db, 902, visit.draft)
        assert row.status == "active" and db.get(Reminder, (row.id, 1)) is None
    assert reminders.process_one()
    assert state(visit) == "sent"


@pytest.mark.parametrize("action", ["move", "cancel", "started", "no_chat"])
def test_change_after_claim(visit, action):
    with Session(engine) as db, db.begin():
        key = reminders.claim(db)
    assert state(visit) == "sending"
    assert not reminders.process_one()
    with Session(engine) as db, db.begin():
        if action == "move":
            clients.move(
                db,
                db.get(Account, visit.actor),
                visit.bid,
                {"session_id": visit.target, "assignment_version": 1},
            )
        elif action == "cancel":
            assert booking.cancel(db, visit.bid, 1, uid=901) == "cancelled"
        elif action == "started":
            visit.now += timedelta(hours=1)
        else:
            db.get(Client, visit.cid).telegram_user_id = None
    with Session(engine) as db, db.begin():
        reminders.deliver(db, key)
    assert state(visit) == "skipped"
    assert not reminders.process_one()
    visit.send.assert_not_called()
    if action == "move":
        visit.now = visit.due + timedelta(hours=2)
        assert reminders.process_one()
        assert "17:00 МСК" in visit.send.call_args.args[1]["text"]
        assert state(visit, 2) == "sent"
        assert not reminders.process_one()


@pytest.mark.parametrize(
    "failure,expected",
    [(telegram.RecipientUnavailable, "failed"), (telegram.DeliveryError, "unknown")],
)
def test_delivery_failure(visit, failure, expected):
    visit.send.side_effect = failure
    assert reminders.process_one()
    assert not reminders.process_one()
    visit.send.assert_called_once()
    assert state(visit) == expected
    with Session(engine) as db:
        assert db.get(Booking, visit.bid).status == "active"


def test_lifespan(visit, monkeypatch):
    with browser():
        pass
    assert state(visit) == "pending"
    done = Signal()
    visit.send.side_effect = lambda *_: done.set()
    monkeypatch.setenv("TELEGRAM_BOT_TOKEN", "stub")
    with browser():
        assert done.wait(timeout=5)
    assert state(visit) == "sent"
    with browser():
        pass
    visit.send.assert_called_once()
