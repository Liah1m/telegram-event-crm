# Event CRM

[![CI](https://github.com/Liah1m/telegram-event-crm/actions/workflows/ci.yml/badge.svg?branch=main)](https://github.com/Liah1m/telegram-event-crm/actions/workflows/ci.yml)
`Python 3.12` · `FastAPI` · `PostgreSQL 17` · `SQLAlchemy` · `Jinja2`

CRM для групповых занятий и мероприятий. Клиенты записываются через Telegram, команда управляет расписанием и посещаемостью в веб-кабинете.

[Запуск](#запуск) · [Архитектура](docs/architecture/architecture.md) · [Тесты](tests/README.md)

**[Два клиента и одно место](docs/last-seat.md)** · Сценарий записи, диаграмма транзакций, SQL и интеграционный тест.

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

Нужны **Git** и **Docker** с поддержкой `docker compose up --wait`. Если используете Docker Desktop, запустите его.

**1. Клонируйте репозиторий**

```sh
git clone https://github.com/Liah1m/telegram-event-crm.git
cd telegram-event-crm
```

<a id="telegram-для-локальной-проверки"></a>

**2. До первого запуска добавьте токен Telegram-бота в `.env`**

Скопируйте [`.env.example`](.env.example) в `.env` в корне проекта. Вставьте токен от [@BotFather](https://t.me/BotFather) после знака `=` и сохраните файл.

```dotenv
TELEGRAM_BOT_TOKEN=
```

Для запуска только веб-кабинета пропустите этот шаг. Без токена бот и напоминания отключены.

**3. Запустите проект одной командой**

```sh
docker compose up --build -d --wait
```

Docker подготовит окружение, установит зависимости, запустит PostgreSQL, применит миграции и поднимет приложение.

**4. Создайте владельца и задайте пароль** · Один раз

```sh
docker compose exec web python -m apps.backend.access
```

Введите логин и дважды пароль. Пароль при вводе не отображается. Откройте [веб-кабинет](http://127.0.0.1:8000/login).

Остановка с сохранением данных — `docker compose down`.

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
