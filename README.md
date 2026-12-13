# Event CRM

Запись на мероприятия через Telegram и веб-кабинет для команды.

## Возможности

- **Telegram** — запись, анкеты, отмена визита и напоминания.
- **Расписание** — события, сеансы, шаблоны и лимиты мест.
- **Записи** — недельный календарь, ручная запись, переносы и посещаемость.
- **Клиенты** — контакты, поиск и история визитов.
- **Команда** — роли и управление доступом.
- **Отчётность** — статистика за период, журнал действий и экспорт клиентов в Excel.

<a href="docs/screenshots/bookings.png"><img src="docs/screenshots/bookings.png" width="100%" alt="Календарь записей"></a>

<a href="docs/screenshots/client.png"><img src="docs/screenshots/client.png" width="100%" alt="Карточка клиента"></a>

## Запуск

Нужны Git, Docker с Compose и uv 0.11.28.

**Первый запуск**

```sh
git clone https://github.com/Liah1m/event-crm.git
cd event-crm
uv python install 3.12
uv sync --locked
uv run --locked scripts/local-env.py
docker compose up -d --wait db
uv run --locked --env-file .env alembic upgrade head
uv run --locked --env-file .env python -m apps.backend.access
```

Последняя команда создаёт владельца. Введите логин и пароль.

**Веб-кабинет** · [Открыть страницу входа](http://127.0.0.1:8000/login)

```sh
docker compose up -d --wait db
uv run --locked --env-file .env uvicorn apps.backend.main:app --host 127.0.0.1 --port 8000
```

<a id="telegram-для-локальной-проверки"></a>

**Telegram-бот** · Необязательно

Для бота и напоминаний задайте `TELEGRAM_BOT_TOKEN` в `.env` до запуска веб-кабинета. В отдельном терминале из корня проекта выполните

```sh
uv run --locked --env-file .env python -m apps.backend.telegram
```

## Карта проекта и архитектура

Единый сервер на FastAPI, веб-интерфейс на Jinja2 и общая база PostgreSQL 17.

| Путь | Назначение |
| --- | --- |
| [apps/backend/](apps/backend/) | API, бизнес-логика, Telegram-бот и миграции Alembic |
| [apps/frontend/](apps/frontend/) | HTML-шаблоны, CSS и JavaScript |
| [docs/architecture/](docs/architecture/architecture.md) | Архитектура и [технические решения](docs/architecture/decisions/) |
| [docs/system/](docs/system/system-overview.md) | Модули и связи между ними |
| [specs/](specs/README.md) | Спецификации функций |
| [tests/](tests/) и [scripts/](scripts/) | Тесты и служебные скрипты |
