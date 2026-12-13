# Тесты Event CRM

Выполните [первый запуск](../README.md#запуск) до шага создания владельца. Тесты создают свои учётные записи во временной схеме локальной базы eventcrm. Для Telegram используются имитации ответов API.

## Запуск из корня проекта

```sh
docker compose up -d --wait db
uv run --locked --env-file .env alembic check
uv run --locked --env-file .env pytest -q
```

| Набор | Что проверяет |
| --- | --- |
| [Модульные тесты](unit/) | Права доступа, даты, отмена, отображение и формирование XLSX |
| [Интеграционные тесты](integration/) | HTTP-запросы, транзакции PostgreSQL, миграции и доставка уведомлений |
| [Конкурентные запросы](integration/test_client_races.py) | Последнее место при записи с сайта и из Telegram, параллельные переносы |

## Проверки кода и документации

Для команд Node.js нужна версия 22 или новее. Полный набор проверок запускается в [GitHub Actions](../.github/workflows/ci.yml).

```sh
uv run --locked ruff check apps tests scripts/local-env.py
uv run --locked ruff format --check apps tests scripts/local-env.py
uv run --locked python -m compileall -q apps
node --check apps/frontend/static/schedule.js
node --check apps/frontend/static/ui.js
node scripts/validate-docs.mjs
node --test tests/unit/validate-docs.test.mjs tests/unit/create-project.test.mjs
```
