from secrets import token_urlsafe

import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy.orm import Session

from apps.backend.access import bootstrap, engine
from apps.backend.main import app
from apps.backend.web import database


@pytest.fixture(scope="session", autouse=True)
def migrate(isolated_schema):
    with engine.connect() as conn:
        assert conn.exec_driver_sql("select current_schema()").scalar_one() == isolated_schema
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
