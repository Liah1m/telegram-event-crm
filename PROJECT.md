# Состояние проекта

**Статус:** approved
**Пакет:** v4

## Состав текущего пакета

| Документ | Содержание | Состояние |
| --- | --- | --- |
| [Продукт](docs/product/product.md) | Границы первой версии и признаки успеха | approved v4 |
| [Система](docs/system/system-overview.md) | Сценарии, роли и владельцы данных | approved v4 |
| [Глоссарий](docs/glossary/glossary.md) | Различие события, сеанса и записи | approved v4 |
| [Архитектура](docs/architecture/architecture.md) | Стек, доступ, окружения и время | approved v4 |
| [ADR-0001](docs/architecture/decisions/0001-application.md) | Единый сервер и PostgreSQL | approved v4 |
| [Расписание](specs/schedule/spec.md) | Свои поля анкеты, время напоминания, лимиты, заполнение недели и месяца, правка дня | approved v4 |
| [Запись через Telegram](specs/booking/spec.md) | Несколько записей и срок отмены для каждого события | approved v4 |
| [Общий кабинет](specs/clients/spec.md) | Карточки, ручная запись, переносы, отмена и посещаемость | approved v4 |
| [Роли и доступ](specs/access/spec.md) | Полномочия трёх ролей, управление командой и отзыв доступа | approved v4 |
| [Напоминания](specs/reminders/spec.md) | Настройка, отправка и обработка переносов | approved v4 |
| [Отчётность](specs/reports/spec.md) | Статистика, журнал и экспорт клиентов в Excel | approved v4 |

## История решений пользователя

| Пакет | Что утверждено | Основание |
| --- | --- | --- |
| v4 | Весь пакет из коммита [`72daa4e`](https://github.com/Liah1m/telegram-event-crm/commit/72daa4e), включая шесть спецификаций | 12.12.2026 пользователь утвердил представленную редакцию v4 |

## Решения по функциям

| Функция | Ревизия | Что утверждено | Основание |
| --- | --- | --- | --- |
| [Запись через Telegram](specs/booking/spec.md) | v4 | Предложение №1, один экран и навигация | 13.12.2026 пользователь согласовал показанный проект изменений |
| [Запись через Telegram](specs/booking/spec.md) | v5 | Предложение №2, новое меню по /start | 13.12.2026 пользователь утвердил v5 и поручил реализацию |
| [Общий кабинет](specs/clients/spec.md) | v5 | Предложение №1, записи по дням и отдельная настройка расписания | 13.12.2026 пользователь утвердил v5 и поручил реализацию |

## Принятые модули

| Модуль | Ревизия | Коммит |
| --- | --- | --- |
| [Доступ](specs/access/tasks.md#приёмка) | v2 | [`55ec9be`](https://github.com/Liah1m/telegram-event-crm/commit/55ec9be) |
| [Расписание](specs/schedule/tasks.md#приёмка) | v4 | [`c298670`](https://github.com/Liah1m/telegram-event-crm/commit/c298670) |
| [Telegram](specs/booking/tasks.md#приёмка-v5) | v5 | [`c0159a7`](https://github.com/Liah1m/telegram-event-crm/commit/c0159a7) |
| [Кабинет](specs/clients/tasks.md#приёмка-v5) | v5 | [`0d34628`](https://github.com/Liah1m/telegram-event-crm/commit/0d34628) |
| [Напоминания](specs/reminders/tasks.md#приёмка-v1) | v1 | [`86d0fb9`](https://github.com/Liah1m/telegram-event-crm/commit/86d0fb9) |
| [Отчётность](specs/reports/tasks.md#приёмка-v1) | v1 | [`44e2d71`](https://github.com/Liah1m/telegram-event-crm/commit/44e2d71) |

13.12.2026 пользователь принял кабинет v5, оформление сайта и Telegram по макету №1, диалог v5, напоминания v1 и отчётность v1. Прежние редакции Telegram v3 и v4 сохранены в [`3ef8bea`](https://github.com/Liah1m/telegram-event-crm/commit/3ef8bea) и [`e861c9c`](https://github.com/Liah1m/telegram-event-crm/commit/e861c9c), кабинета v4 — в [`d820f24`](https://github.com/Liah1m/telegram-event-crm/commit/d820f24).

## Продолжение

Пакет v4 утверждён, все шесть модулей приняты. Локальная база обновлена до миграции 0005. [Открытая версия](https://github.com/Liah1m/telegram-event-crm) ведётся отдельно от исходного приватного репозитория.

### Локальный запуск в Docker

Согласовано предложение №1. Для запуска бота добавьте токен Telegram в .env до первого запуска. [Инструкция](README.md#запуск) содержит отдельную команду создания владельца. Проверены чистая установка без токена, миграции, создание владельца, вход после пересоздания контейнеров и запуск опроса с имитацией Telegram. Контракты функций пакета v4 сохранены. Активных поручений по разработке нет.
