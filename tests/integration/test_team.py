import re
from secrets import token_urlsafe

import pytest
from alembic import command
from alembic.config import Config
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session

from apps.backend.access import bootstrap, engine
from apps.backend.main import app, database
from apps.backend.models import Account, Audit


@pytest.fixture(scope="session", autouse=True)
def migrate():
    command.upgrade(Config("alembic.ini"), "head")


@pytest.fixture
def team():
    # Каждый HTTP-запрос фиксирует свой savepoint внутри откатываемого теста.
    with engine.connect() as conn:
        outer = conn.begin()

        def sessions():
            with Session(bind=conn, join_transaction_mode="create_savepoint") as db:
                yield db

        app.dependency_overrides[database] = sessions
        password = token_urlsafe()
        try:
            with Session(bind=conn, join_transaction_mode="create_savepoint") as db, db.begin():
                bootstrap(db, "lead", password)
            yield conn, password
        finally:
            app.dependency_overrides.clear()
            outer.rollback()


def browser():
    return TestClient(app, base_url="https://testserver", follow_redirects=False)


def token(response):
    assert response.status_code == 200
    return re.search(r'name="csrf" value="([^"]+)"', response.text)[1]


def login(name, password, expected=303):
    client = browser()
    response = client.post(
        "/login", data={"csrf": token(client.get("/login")), "login": name, "password": password}
    )
    assert response.status_code == expected
    if expected == 303:
        assert "HttpOnly" in response.headers["set-cookie"]
        assert "Secure" in response.headers["set-cookie"]
    return client


def post(client, path, **data):
    return client.post(path, data={"csrf": token(client.get("/schedule")), **data})


def member_id(conn, name):
    return conn.scalar(select(Account.id).where(Account.login == name))


def test_create_and_limit_access(team):
    conn, pw = team
    owner = login("lead", pw)
    for role in ["admin", "employee"]:
        assert post(owner, "/team", login=role, role=role, password=pw).status_code == 303
        assert post(owner, "/team", login=role.upper(), role=role, password=pw).status_code == 409
        client = login(role, pw)
        schedule = client.get("/schedule")
        assert schedule.status_code == 200 and "/team" not in schedule.text
        assert client.get("/team").status_code == 403
        target = member_id(conn, role)
        for path in ["/team", f"/team/{target}/role", f"/team/{target}/status"]:
            assert (
                post(
                    client, path, login="other", role="admin", active="false", password=pw
                ).status_code
                == 403
            )
        assert not member_id(conn, "other")
    html = owner.get("/team").text
    assert "employee" in html and "admin" in html and pw not in html and "$argon2" not in html
    assert conn.scalars(select(Audit.action).order_by(Audit.id)).all() == [
        "owner.create",
        "team.create",
        "team.create",
    ]


def test_revoke_all(team):
    conn, pw = team
    owner = login("lead", pw)
    post(owner, "/team", login="staff", role="admin", password=pw)
    path = f"/team/{member_id(conn, 'staff')}"
    clients = [login("staff", pw) for _ in range(2)]
    assert post(owner, path + "/role", role="employee").status_code == 303
    assert all(c.get("/schedule").status_code == 403 for c in clients)
    clients = [login("staff", pw) for _ in range(2)]
    assert "Сотрудник" in clients[0].get("/schedule").text
    assert post(owner, path + "/status", active="false").status_code == 303
    assert all(c.get("/schedule").status_code == 403 for c in clients)
    login("staff", pw, 400)
    assert post(owner, path + "/status", active="true").status_code == 303
    assert all(c.get("/schedule").status_code == 403 for c in clients)
    assert login("staff", pw).get("/schedule").status_code == 200


def test_owner_protection(team):
    conn, pw = team
    owner = login("lead", pw)
    path = f"/team/{member_id(conn, 'lead')}"
    assert post(owner, path + "/role", role="employee").status_code == 403
    assert post(owner, path + "/status", active="false").status_code == 403
    assert post(owner, "/team", role="owner", login="second", password=pw).status_code == 400
    assert owner.get("/team").status_code == 200
    with (
        Session(bind=conn, join_transaction_mode="create_savepoint") as db,
        pytest.raises(ValueError),
    ):
        bootstrap(db, "second", pw)
    assert conn.scalars(select(Account.role)).all() == ["owner"]


def test_login_logout_csrf(team):
    conn, pw = team
    assert browser().get("/team").status_code == 403
    assert browser().post("/login", data={"login": "lead", "password": pw}).status_code == 403
    login("lead", token_urlsafe(), 400)
    client = login("lead", pw)
    assert (
        client.post("/team", data={"login": "extra", "role": "admin", "password": pw}).status_code
        == 403
    )
    assert member_id(conn, "extra") is None
    old = client.cookies.get("__Host-crm")
    assert post(client, "/logout").status_code == 303
    client.cookies.set("__Host-crm", old)
    assert client.get("/team").status_code == 403


def test_invalid_input_and_audit(team):
    conn, pw = team
    login("bad\x00name", pw, 400)
    owner = login("lead", pw)
    assert post(owner, "/team", login=" ", password=pw, role="admin").status_code == 400
    assert post(owner, "/team", login="<staff>", password=pw, role="employee").status_code == 303
    html = owner.get("/team").text
    assert "&lt;staff&gt;" in html and "<staff>" not in html
    path = f"/team/{member_id(conn, '<staff>')}"
    assert post(owner, path + "/role", role="owner").status_code == 400
    assert post(owner, path + "/status", active="no").status_code == 400
    assert post(owner, "/team/9999999999999/status", active="false").status_code == 404
    assert post(owner, path + "/role", role="admin").status_code == 303
    assert post(owner, path + "/status", active="false").status_code == 303
    assert conn.scalars(select(Audit.action).order_by(Audit.id)).all() == [
        "owner.create",
        "team.create",
        "team.role.admin",
        "team.active.False",
    ]
