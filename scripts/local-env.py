"""Создать локальные настройки без перезаписи существующих секретов."""

from pathlib import Path
from secrets import token_urlsafe

if __name__ == "__main__":
    with Path(".env").open("x", encoding="utf-8") as out:
        for key, url_key, port, db in [
            ("POSTGRES_PASSWORD", "DATABASE_URL", 55432, "eventcrm"),
            ("TEST_DB_PASSWORD", "TEST_DATABASE_URL", 55433, "eventcrm_test"),
        ]:
            password = token_urlsafe(32)
            print(f"{key}={password}", file=out)
            print(
                f"{url_key}=postgresql+psycopg://postgres:{password}@127.0.0.1:{port}/{db}",
                file=out,
            )
        print("CRM_LOCAL_HTTP=1", file=out)
