# Event CRM

[![CI](https://github.com/Liah1m/telegram-event-crm/actions/workflows/ci.yml/badge.svg?branch=main)](https://github.com/Liah1m/telegram-event-crm/actions/workflows/ci.yml)
`Python 3.12` · `FastAPI` · `PostgreSQL 17` · `SQLAlchemy` · `Jinja2`

CRM для групповых занятий и мероприятий. Клиенты записываются через Telegram, команда управляет расписанием и посещаемостью в веб-кабинете.

[Запуск](#запуск) · [Архитектура](docs/architecture/architecture.md) · [Тесты](tests/README.md)

## Возможности

| Для кого | Возможности |
| --- | --- |
| Клиент | Запись в Telegram, анкета, напоминания и отмена визита |
| Сотрудник | Календарь, карточки клиентов, ручная запись, переносы, посещаемость и статистика |
| Администратор | Управление событиями, шаблонами расписания и вместимостью сеансов |
| Владелец | Управление доступом, журнал действий и выгрузка клиентов в Excel |

**Календарь записей** · Свободные места и участники по дням недели

<a href="docs/screenshots/bookings.png"><img src="docs/screenshots/bookings.png" width="100%" alt="Календарь записей"></a>

**Карточка клиента** · Контакты и история визитов на демоданных

<a href="docs/screenshots/client.png"><img src="docs/screenshots/client.png" width="100%" alt="Карточка клиента"></a>

## Запуск

Понадобятся Git, Docker с Compose и uv 0.11.28. Для локального запуска сайта токен Telegram не нужен.

**Первый запуск**

```sh
git clone https://github.com/Liah1m/telegram-event-crm.git
cd telegram-event-crm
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

**Telegram-бот и напоминания**

Добавьте `TELEGRAM_BOT_TOKEN` в `.env`, перезапустите веб-кабинет и запустите бота во втором терминале из корня проекта.

```sh
uv run --locked --env-file .env python -m apps.backend.telegram
```

## Карта проекта и архитектура

Модульный монолит. Сайт и бот используют общую [логику записи](apps/backend/booking.py). Защиту от двойного бронирования последнего места проверяет [тест с двумя одновременными запросами](tests/integration/test_client_races.py).

| Каталог | Назначение |
| --- | --- |
| [apps/backend/](apps/backend/) | [FastAPI](apps/backend/main.py), [маршруты](apps/backend/routes/), [Telegram](apps/backend/telegram.py), [напоминания](apps/backend/reminders.py) |
| [apps/backend/migrations/](apps/backend/migrations/) | Миграции Alembic для [моделей SQLAlchemy](apps/backend/models.py) |
| [apps/frontend/](apps/frontend/) | [Шаблоны Jinja2](apps/frontend/templates/) и [статика](apps/frontend/static/) |
| [tests/](tests/) | Модульные и интеграционные тесты с PostgreSQL |
| [scripts/](scripts/) | Настройка окружения и проверка документации |
| [docs/](docs/) | [Схема приложения](docs/architecture/architecture.md), [архитектурные решения](docs/architecture/decisions/) |
| [specs/](specs/) | Контракты функций и критерии приёмки |
