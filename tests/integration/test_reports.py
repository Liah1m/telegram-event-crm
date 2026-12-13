from datetime import datetime, timedelta
from io import BytesIO

import pytest
from openpyxl import load_workbook
from sqlalchemy import insert, select, update

from apps.backend import schedule
from apps.backend.models import Account, Audit, Booking, Client, Event, Slot

from .helpers import browser, login, post


def test_statistics(team, monkeypatch):
    conn, password = team
    now = datetime(2031, 3, 10, 0, tzinfo=schedule.MSK)
    monkeypatch.setattr(schedule, "now", lambda: now)
    web = login("lead", password)
    assert web.get("/").text.count("<dd>0</dd>") == 5
    assert web.get("/?from=bad").status_code == 400
    assert browser().get("/").headers["location"] == "/login"
    event = conn.scalar(
        insert(Event).values(name="Тест", fields=[], cancel_before_minutes=0).returning(Event.id)
    )
    cid = conn.scalar(insert(Client).values(full_name="Тест").returning(Client.id))
    slots = [
        conn.scalar(
            insert(Slot)
            .values(event_id=event, starts_at=now + timedelta(seconds=i), capacity=10)
            .returning(Slot.id)
        )
        for i in (-1, 0, 86399, 86400)
    ]
    for sid, status in zip(
        [*slots, slots[1], slots[1], slots[1]],
        ["active"] * 4 + ["attended", "no_show", "cancelled"],
    ):
        conn.execute(
            insert(Booking).values(
                session_id=sid,
                client_id=cid,
                status=status,
                source="web",
                settings_version=1,
                cancel_until=now,
            )
        )
    html = web.get("/").text
    assert "<dd>5</dd>" in html and "<dd>2</dd>" in html and html.count("<dd>1</dd>") == 3
    assert "<dd>7</dd>" in web.get("/?from=2031-03-09&to=2031-03-11").text
    conn.execute(update(Booking).where(Booking.status == "attended").values(status="no_show"))
    assert "Неявки</dt><dd>2" in web.get("/").text
    result = post(web, "/clients/export")
    assert result.status_code == 200
    assert list(load_workbook(BytesIO(result.content)).active.values)[1:] == [
        (cid, "Тест", None, None)
    ]
    bid = conn.scalar(select(Booking.id).where(Booking.session_id == slots[2]))
    conn.execute(update(Booking).where(Booking.session_id == slots[3]).values(status="cancelled"))
    staff = member(conn, password, "employee")
    assert (
        post(staff, f"/bookings/{bid}/move", session_id=slots[3], assignment_version=1).status_code
        == 303
    )
    log = web.get("/audit").text
    assert f"Запись №{bid}" in log and "employee" in log
    assert f"Сеанс №{slots[2]} → №{slots[3]}" in log
    assert log.index("Перенос записи") < log.index("Выгрузка Excel")
    assert "Строк в файле — 1" in log
    assert "<dd>4</dd>" in web.get("/").text


def member(conn, password, role):
    conn.execute(
        insert(Account).values(
            login=role, role=role, password_hash=conn.scalar(select(Account.password_hash))
        )
    )
    return login(role, password)


@pytest.mark.parametrize("role", ["admin", "employee"])
def test_permissions(team, role):
    conn, password = team
    web = member(conn, password, role)
    assert web.get("/").status_code == 200
    assert "/audit" not in web.get("/").text
    assert "/clients/export" not in web.get("/clients").text
    assert web.get("/audit").status_code == 403
    assert post(web, "/clients/export").status_code == 403
    assert browser().get("/audit").status_code == 403
    assert browser().post("/clients/export").status_code == 403
    assert not conn.scalar(select(Audit.id).where(Audit.action == "clients.export"))


def test_file_and_rollback(team):
    conn, password = team
    web = login("lead", password)
    path = "/clients/export"
    assert path in web.get("/clients").text
    assert web.post(path).status_code == 403
    with conn.begin_nested() as tx:
        result = post(web, path)
        assert result.status_code == 200
        assert list(load_workbook(BytesIO(result.content)).active.values) == [
            ("ID", "ФИО", "Телефон", "Почта")
        ]
        assert "Строк в файле — 0" in web.get("/audit").text
        tx.rollback()
    assert "Выгрузка Excel" not in web.get("/audit").text
    cid = conn.scalar(
        insert(Client)
        .values(full_name="=1+1", phone="+00123456789", telegram_user_id=1234567)
        .returning(Client.id)
    )
    result = post(web, path)
    assert result.headers["cache-control"] == "no-store"
    assert 'filename="clients.xlsx"' in result.headers["content-disposition"]
    book = load_workbook(BytesIO(result.content))
    assert book.sheetnames == ["Клиенты"]
    assert list(book.active.values)[1:] == [(cid, "=1+1", "+00123456789", None)]
    assert book.active["B2"].data_type == book.active["C2"].data_type == "s"
    log = web.get("/audit").text
    assert "=1+1" not in log and "+00123456789" not in log
