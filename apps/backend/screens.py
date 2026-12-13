"""Оформление экранов личного чата."""

from html import escape

from . import schedule

PAGE = 8
BOOK = ("📅 Записаться", ["events"])
MINE = ("📋 Мои записи", ["mine"])
HOME = ("🏠 В меню", ["home"])
MENU = [[BOOK], [MINE]]
END = [[MINE], [BOOK, HOME]]
MONTHS = [
    "января",
    "февраля",
    "марта",
    "апреля",
    "мая",
    "июня",
    "июля",
    "августа",
    "сентября",
    "октября",
    "ноября",
    "декабря",
]
DAYS = ["Понедельник", "Вторник", "Среда", "Четверг", "Пятница", "Суббота", "Воскресенье"]


SHORT_DAYS = ["Пн", "Вт", "Ср", "Чт", "Пт", "Сб", "Вс"]


def nav(action):
    return [("← Назад", action), HOME]


def short(value, limit=320):
    return value if len(value) <= limit else value[: limit - 1] + "…"


def safe(value):
    return escape(short(value), quote=False)


def date_label(day, compact=False):
    month = MONTHS[day.month - 1]
    weekday = DAYS[day.weekday()]
    if compact:
        suffix = f" {day.year}" if day.year != schedule.now().year else ""
        return f"{SHORT_DAYS[day.weekday()]}, {day.day} {month}{suffix}"
    return f"{weekday}, {day.day} {month} {day.year}"


def stamp(value):
    local = value.astimezone(schedule.MSK)
    return f"{date_label(local)} в {local:%H:%M} МСК"


def deadline(start, until):
    now = schedule.now()
    if now > until or now >= start:
        return "Срок самостоятельной отмены истёк. Для отмены обратитесь к владельцу."
    if until == start:
        return "Отменить можно до начала сеанса."
    local = until.astimezone(schedule.MSK)
    return f"Отменить можно до {local:%H:%M} МСК {local.day} {MONTHS[local.month - 1]} {local.year} включительно."


def describe(event, slot, until):
    return (
        f"<b>{safe(event.name)}</b>\n{stamp(slot.starts_at)}\n\n{deadline(slot.starts_at, until)}"
    )


def places(n):
    word = "мест"
    if not 11 <= n % 100 <= 14:
        if n % 10 == 1:
            word = "место"
        elif 2 <= n % 10 <= 4:
            word = "места"
    return f"{n} {word}"


def step(event, number, title):
    total = 5 if event.fields else 4
    return f"<b>{safe(event.name)}</b>\nШаг {number} из {total}\n\n<b>{title}</b>"


def arrows(action, page, count):
    row = []
    if page:
        row.append(("‹ Ранее", [*action, page - 1]))
    if page + 1 < count:
        row.append(("Далее ›", [*action, page + 1]))
    return [row] if row else []


def summary_pages(lines):
    # Режем до HTML-экранирования. Оставляем место под заголовок и условия отмены.
    parts = []
    current = ""
    for line in lines:
        if current and len(current) + len(line) + 1 > 1300:
            parts.append(current)
            current = ""
        if current:
            current += "\n"
        while len(line) > 1300:
            parts.append(line[:1300])
            line = line[1300:]
        current += line
    return [escape(p, quote=False) for p in [*parts, current]]
