from datetime import datetime, timedelta

import pytest
from sqlalchemy import insert, select, update

from apps.backend import schedule
from apps.backend.models import Account, Audit, Booking, Client, Event, Reminder, Slot

from .helpers import browser, login, post


@pytest.fixture
def setup(team, monkeypatch):
    conn, password = team
    now = datetime(2031, 3, 10, 12, tzinfo=schedule.MSK)
    monkeypatch.setattr(schedule, "now", lambda: now)
    eid = conn.scalar(
        insert(Event)
        .values(
            name="Керамика",
            cancel_before_minutes=120,
            reminder_minutes=30,
            fields=[
                {"key": "phone", "label": "Телефон", "required": True},
                {"key": "level", "label": "Уровень", "required": True},
            ],
        )
        .returning(Event.id)
    )
    slots = [
        conn.scalar(
            insert(Slot)
            .values(event_id=eid, starts_at=now + timedelta(hours=i), capacity=1)
            .returning(Slot.id)
        )
        for i in [1, 3, 4]
    ]
    return conn, password, now, slots


def member(conn, password, role):
    if role == "owner":
        return login("lead", password)
    conn.execute(
        insert(Account).values(
            login=role, role=role, password_hash=conn.scalar(select(Account.password_hash))
        )
    )
    return login(role, password)


def create(web, sid, **fields):
    data = {
        "session_id": sid,
        "settings_version": 1,
        "request_key": str(sid),
        "phone": "+00000000000",
        "level": "Базовый",
    }
    return post(web, "/bookings", **(data | fields)).status_code


@pytest.mark.parametrize("role", ["owner", "admin", "employee"])
def test_contacts_and_cancel(setup, role):
    conn, password, _, (a, b, _) = setup
    web = member(conn, password, role)
    assert "Записей пока нет" in web.get("/bookings").text
    assert "Создать новую карточку" in web.get("/bookings?new").text
    assert "Уровень" in web.get(f"/bookings?session_id={a}").text
    assert create(web, a, level=" ") == 400
    assert create(web, a, settings_version=2) == 409
    assert not conn.scalar(select(Client.id))
    assert create(web, a) == create(web, a) == 303
    cid = conn.scalar(select(Client.id))
    assert conn.scalar(select(Client.telegram_user_id)) is None
    assert not conn.scalar(select(Reminder.booking_id))
    assert create(web, b, client_id=cid) == 303
    assert create(web, b, request_key="duplicate") == 409
    assert conn.scalars(select(Client.id)).all() == [cid]
    assert web.get("/clients").text.count("data-item") == 1
    card = f"/clients/{cid}"
    assert f"Клиент №{cid}" in web.get(card).text
    assert (
        post(
            web, card, full_name="Тест <А>", email="a@example.invalid", telegram_user_id="333"
        ).status_code
        == 303
    )
    assert post(web, card, phone="5", full_name="Ошибка").status_code == 400
    assert not conn.scalar(select(Client.telegram_user_id))
    owner = login("lead", password)
    html = owner.get("/bookings").text
    assert html.count("<small>+00000000000</small>") == 2 and html.count("Тест &lt;А&gt;") == 4
    assert html.index("13:00") < html.index("15:00")
    assert owner.get(card).text.count("Базовый") == 2
    bid = conn.scalar(select(Booking.id).where(Booking.session_id == a))
    for _ in range(2):
        assert post(web, f"/bookings/{bid}/cancel").status_code == 303
    assert conn.scalars(select(Booking.status).order_by(Booking.id)).all() == [
        "cancelled",
        "active",
    ]
    assert conn.scalars(select(Audit.action).where(Audit.action == "booking.cancel")).all() == [
        "booking.cancel"
    ]
    assert "Отменена" in owner.get(card).text
    assert create(web, a, request_key="again") == 303
    if role == "employee":
        assert post(web, f"/sessions/{a}/close").status_code == 403


def test_access(setup):
    conn, password, *_ = setup
    guest = browser()
    owner = login("lead", password)
    for path in ["/clients", "/clients/1", "/bookings", "/bookings?new", "/bookings?move=1"]:
        assert guest.get(path).status_code == 403
    for path in [
        "/clients/1",
        "/bookings",
        "/bookings/1/move",
        "/bookings/1/attendance",
        "/bookings/1/cancel",
    ]:
        assert guest.post(path).status_code == owner.post(path).status_code == 403
    assert not conn.scalar(select(Client.id))


@pytest.mark.parametrize("role", ["owner", "admin", "employee"])
def test_move_and_attendance(setup, monkeypatch, role):
    conn, password, now, (a, b, c) = setup
    web = member(conn, password, role)
    cid = conn.scalar(insert(Client).values(telegram_user_id=301).returning(Client.id))
    assert create(web, a, client_id=cid) == 303
    assert create(web, b) == 303
    bid = conn.scalar(select(Booking.id).where(Booking.client_id == cid))
    path = f"/bookings/{bid}"
    assert "14:00 МСК" in web.get(f"/bookings?move={bid}").text
    for target, version, result in [(b, 1, 409), (c, 2, 409), (c, 1, 303), (a, 1, 409)]:
        assert (
            post(web, path + "/move", session_id=target, assignment_version=version).status_code
            == result
        )
        if target == b:
            assert conn.scalar(select(Booking.session_id).where(Booking.id == bid)) == a
    assert post(web, path + "/cancel", assignment_version=1).status_code == 409
    row = conn.execute(select(Booking).where(Booking.id == bid)).one()
    assert row.session_id == c and row.cancel_until == now + timedelta(hours=2)
    assert row.answers[0]["value"] == "Базовый"
    assert conn.execute(
        select(Reminder.state, Reminder.due_at).order_by(Reminder.assignment_version)
    ).all() == [("skipped", now + timedelta(minutes=30)), ("pending", now + timedelta(minutes=210))]
    assert conn.execute(
        select(Audit.from_session_id, Audit.to_session_id).where(Audit.action == "booking.move")
    ).one() == (a, c)
    assert post(web, path + "/attendance", status="attended").status_code == 409
    monkeypatch.setattr(schedule, "now", lambda: now + timedelta(hours=4))
    assert post(web, path + "/cancel").status_code == 409
    for status in ["no_show", "attended"]:
        assert post(web, path + "/attendance", status=status).status_code == 303
    assert conn.scalars(select(Booking.id).where(Booking.status == "attended")).all() == [bid]
    assert conn.scalars(select(Audit.action).order_by(Audit.id)).all()[-2:] == [
        "booking.no_show",
        "booking.attended",
    ]
    conn.execute(update(Booking).where(Booking.id == bid).values(status="cancelled"))
    assert post(web, path + "/attendance", status="attended").status_code == 409


def test_invalid_move_targets(setup):
    conn, password, now, (a, b, c) = setup
    web = login("lead", password)
    assert create(web, a) == 303
    cid = conn.scalar(select(Client.id))
    assert create(web, b, client_id=cid) == 303
    bid = conn.scalar(select(Booking.id).where(Booking.session_id == a))
    conn.execute(update(Slot).where(Slot.id == b).values(capacity=3))
    other = conn.scalar(
        insert(Event).values(name="Другое", fields=[], cancel_before_minutes=0).returning(Event.id)
    )
    foreign = conn.scalar(
        insert(Slot)
        .values(event_id=other, starts_at=now + timedelta(days=1), capacity=3)
        .returning(Slot.id)
    )
    for target, version in [(a, 1), (b, 1), (foreign, 1), (c, 2)]:
        assert (
            post(
                web,
                f"/bookings/{bid}/move",
                session_id=target,
                assignment_version=1,
                settings_version=version,
            ).status_code
            == 409
        )
    assert conn.scalar(select(Booking.session_id).where(Booking.id == bid)) == a
    assert not conn.scalar(select(Audit.id).where(Audit.action == "booking.move"))
