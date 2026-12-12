import json
from datetime import datetime, timedelta

import pytest
from sqlalchemy import insert, select
from sqlalchemy.orm import Session

from apps.backend import schedule
from apps.backend.models import Booking, Client, Event, Slot

from .helpers import login, post


@pytest.fixture(autouse=True)
def clock(monkeypatch):
    monkeypatch.setattr(schedule, "now", lambda: datetime(2031, 1, 1, 10, 0, tzinfo=schedule.MSK))


def setup_event(conn, user):
    response = post(user, "/events", name="Тест", fields="[]", cancel_before_minutes="60")
    assert response.status_code == 303
    event_id = conn.scalar(select(Event.id).order_by(Event.id.desc()))
    assert user.get(response.headers["location"]).status_code == 200
    return f"/events/{event_id}"


def test_access_and_settings(team):
    conn, pw = team
    owner = login("lead", pw)
    for role in ["admin", "employee"]:
        post(owner, "/team", login=role, password=pw, role=role)
    admin = login("admin", pw)
    staff = login("employee", pw)
    assert post(staff, "/events").status_code == 403
    assert post(admin, "/events", name=" ", fields="[]", cancel_before_minutes=0).status_code == 400
    path = setup_event(conn, admin)
    setup_event(conn, owner)
    fields = json.dumps([{"label": "Вопрос", "required": True}])
    for cancel, reminder in [(-1, 60), (0, 0)]:
        assert (
            post(
                admin,
                path + "/settings",
                revision=1,
                fields=fields,
                cancel_before_minutes=cancel,
                reminder_minutes=reminder,
            ).status_code
            == 400
        )
    assert (
        post(
            admin,
            path + "/settings",
            revision=1,
            fields=fields,
            cancel_before_minutes=120,
            reminder_minutes=60,
        ).status_code
        == 303
    )
    assert conn.execute(
        select(Event.cancel_before_minutes, Event.reminder_minutes).order_by(Event.id)
    ).all() == [(120, 60), (60, None)]
    assert "Вопрос" in owner.get("/schedule").text
    for action in ["settings", "fill", "days", "sessions"]:
        assert post(staff, path + "/" + action).status_code == 403
    assert post(staff, "/sessions/1/close").status_code == 403
    assert "Создать событие" not in staff.get("/schedule").text
    assert "Тест" in staff.get("/schedule").text


def test_fill(team):
    conn, pw = team
    user = login("lead", pw)
    path = setup_event(conn, user)
    with Session(conn, join_transaction_mode="create_savepoint") as db:
        assert not schedule.available(db, conn.scalar(select(Event.id)))
    for value, cap in [("10:00", 1), ("11:00", 0)]:
        assert (
            post(
                user, path + "/sessions", revision=1, day="2031-01-01", time=value, capacity=cap
            ).status_code
            == 400
        )
    manual = {"day": "2031-02-01", "time": "11:00", "capacity": "7"}
    assert post(user, path + "/sessions", revision=1, **manual).status_code == 303
    assert post(user, path + "/sessions", revision=2, **manual).status_code == 409
    args = {
        "day": "2031-02-14",
        "period": "month",
        "slots": json.dumps([{"time": "09:00", "capacity": 2}, {"time": "13:30", "capacity": 3}]),
    }
    for revision, count in [(2, 54), (3, 0)]:
        res = post(user, path + "/fill", revision=revision, **args)
        assert res.status_code == 303
        html = user.get(res.headers["location"]).text
        assert f"Добавлено сеансов: {count}" in html and "01.02.2031 — уже настроено" in html
    assert len(conn.scalars(select(Slot.id)).all()) == 55
    assert conn.scalar(select(Slot.capacity).order_by(Slot.starts_at)) == 7
    args.update(day="2031-01-01", period="week")
    assert "added=8" in post(user, path + "/fill", revision=3, **args).headers["location"]


def test_edit_and_occupancy(team):
    conn, pw = team
    owner = login("lead", pw)
    path = setup_event(conn, owner)
    days = [
        {
            "date": "2031-02-03",
            "slots": [{"time": "10:00", "capacity": 3}, {"time": "14:00", "capacity": 1}],
        },
        {"date": "2031-02-04", "slots": [{"time": "11:00", "capacity": 5}]},
    ]

    def save(rev):
        return post(owner, path + "/days", revision=rev, days=json.dumps(days))

    assert save(1).status_code == 303
    assert save(1).status_code == 409
    event_id = conn.scalar(select(Event.id))
    slot_id = conn.scalar(select(Slot.id).order_by(Slot.starts_at))
    for _ in range(3):
        client_id = conn.scalar(insert(Client).values().returning(Client.id))
        conn.execute(
            insert(Booking).values(
                client_id=client_id,
                session_id=slot_id,
                cancel_until=schedule.now() + timedelta(days=1),
                settings_version=1,
                source="web",
            )
        )
    days.pop()
    days[0]["slots"][0]["capacity"] = 2
    assert save(2).status_code == 409
    assert conn.scalar(select(Slot.capacity).where(Slot.id == slot_id)) == 3
    days[0]["slots"][0]["capacity"] = 5
    days[0]["slots"][1]["time"] = "15:00"
    assert save(2).status_code == 303
    with Session(conn, join_transaction_mode="create_savepoint") as db:
        assert [x.capacity for x in schedule.available(db, event_id)] == [5, 1, 5]
    days[0]["slots"].pop(0)
    assert save(3).status_code == 409
    assert post(owner, f"/sessions/{slot_id}/close", revision=3).status_code == 303
    with Session(conn, join_transaction_mode="create_savepoint") as db:
        assert slot_id not in [s.id for s in schedule.available(db, event_id)]
        assert schedule.occupancy(db, [slot_id]) == {slot_id: 3}
    assert conn.scalar(select(Slot.capacity).order_by(Slot.starts_at.desc())) == 5


def test_racing_edits():
    from concurrent.futures import ThreadPoolExecutor
    from threading import Barrier

    from sqlalchemy import delete

    from apps.backend.access import engine

    with engine.begin() as conn:
        key = conn.scalar(
            insert(Event)
            .values(name="Параллельная правка", fields=[], cancel_before_minutes=0)
            .returning(Event.id)
        )
    ready = Barrier(2)

    def update(cap):
        with Session(engine) as db, db.begin():
            ready.wait(timeout=5)
            try:
                event = schedule.lock_event(db, key, 1)
            except schedule.Conflict:
                return False
            schedule.replace_days(
                db, event, {schedule.now().date(): [{"time": "16:00", "capacity": cap}]}
            )
            event.revision += 1
            return True

    try:
        with ThreadPoolExecutor(max_workers=2) as pool:
            assert sorted(pool.map(update, [2, 4])) == [False, True]
        with Session(engine) as db:
            assert len(schedule.available(db, key)) == 1
    finally:
        with engine.begin() as conn:
            conn.execute(delete(Slot).where(Slot.event_id == key))
            conn.execute(delete(Event).where(Event.id == key))


def test_booking_before_capacity_change():
    """Ожидающий блокировку редактор должен увидеть только что занятую ёмкость."""
    from concurrent.futures import ThreadPoolExecutor
    from threading import Event as Signal

    from sqlalchemy import delete

    from apps.backend.access import engine

    at = schedule.now() + timedelta(days=1)
    with engine.begin() as conn:
        key = conn.scalar(
            insert(Event)
            .values(name="Группа", fields=[], cancel_before_minutes=0)
            .returning(Event.id)
        )
        sid = conn.scalar(
            insert(Slot).values(event_id=key, starts_at=at, capacity=2).returning(Slot.id)
        )
    ready = Signal()

    def reduce():
        with Session(engine) as db, db.begin():
            event = schedule.lock_event(db, key, 1)
            ready.set()
            schedule.replace_days(
                db, event, {at.date(): [{"time": at.strftime("%H:%M"), "capacity": 1}]}
            )

    ids = []
    try:
        with ThreadPoolExecutor(max_workers=1) as pool:
            with engine.begin() as conn:
                conn.execute(select(Slot.id).where(Slot.id == sid).with_for_update())
                task = pool.submit(reduce)
                assert ready.wait(timeout=5)
                for _ in range(2):
                    cid = conn.scalar(insert(Client).values().returning(Client.id))
                    ids.append(cid)
                    conn.execute(
                        insert(Booking).values(
                            client_id=cid,
                            session_id=sid,
                            cancel_until=at,
                            settings_version=1,
                            source="web",
                        )
                    )
            with pytest.raises(schedule.Conflict):
                task.result(timeout=5)
        with Session(engine) as db:
            assert db.get(Slot, sid).capacity == 2
            assert not schedule.available(db, key)
    finally:
        with engine.begin() as conn:
            conn.execute(delete(Booking).where(Booking.session_id == sid))
            conn.execute(delete(Client).where(Client.id.in_(ids)))
            conn.execute(delete(Slot).where(Slot.id == sid))
            conn.execute(delete(Event).where(Event.id == key))
