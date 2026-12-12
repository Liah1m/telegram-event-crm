"""Создать локальные настройки без перезаписи существующих секретов."""

from pathlib import Path
from secrets import token_urlsafe

if __name__ == "__main__":
    with Path(".env").open("x", encoding="utf-8") as out:
        password = token_urlsafe(32)
        print(f"POSTGRES_PASSWORD={password}", file=out)
        print(
            f"DATABASE_URL=postgresql+psycopg://postgres:{password}@127.0.0.1:55432/eventcrm",
            file=out,
        )
        print("CRM_LOCAL_HTTP=1", file=out)
