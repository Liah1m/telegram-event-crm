import os

from sqlalchemy.engine import make_url

# Тестовый процесс использует только отдельную БД.
url = os.environ.get("TEST_DATABASE_URL")
if not url or not (make_url(url).database or "").endswith("_test"):
    raise RuntimeError("Укажите TEST_DATABASE_URL для отдельной базы с суффиксом _test")
os.environ["DATABASE_URL"] = url
os.environ.pop("CRM_LOCAL_HTTP", None)
