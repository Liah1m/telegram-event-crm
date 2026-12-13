"""Каждый прогон получает собственную схему в локальной тестовой базе."""

import os
from uuid import uuid4

import pytest
from sqlalchemy import create_engine
from sqlalchemy.engine import make_url
from sqlalchemy.schema import CreateSchema, DropSchema

url = make_url(os.environ["DATABASE_URL"])
if url.database != "eventcrm" or url.host not in ("localhost", "127.0.0.1"):
    raise RuntimeError("Тесты предназначены для локальной базы eventcrm")

schema = "pytest_" + uuid4().hex
# Задаём путь до импорта приложения, в том числе для соединений Alembic.
isolated = url.update_query_dict({"options": f"-csearch_path={schema}"})
os.environ["DATABASE_URL"] = isolated.render_as_string(hide_password=False)
os.environ.pop("CRM_LOCAL_HTTP", None)
os.environ.pop("TELEGRAM_BOT_TOKEN", None)
os.environ.pop("TELEGRAM_WEBHOOK_SECRET", None)


@pytest.fixture(scope="session")
def isolated_schema():
    admin = create_engine(url)
    with admin.begin() as conn:
        conn.execute(CreateSchema(schema))
    try:
        yield schema
    finally:
        with admin.begin() as conn:
            conn.execute(DropSchema(schema, cascade=True))
        admin.dispose()
