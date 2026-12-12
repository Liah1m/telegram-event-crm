"""Диалог в личном чате. Клиенту передаются только одноразовые ключи кнопок."""

from secrets import token_urlsafe

from sqlalchemy import select

from . import booking, schedule
from .models import Booking, Client, Event, Slot

PAGE = 8
MENU = [("📅 Записаться", ["events"]), ("📋 Мои записи", ["mine"])]
HOME = ("В меню", ["home"])


def stamp(value):
    return value.astimezone(schedule.MSK).strftime("%d.%m.%Y в %H:%M МСК")


def deadline(start, until):
    if schedule.now() > until or schedule.now() >= start:
        return "Срок самостоятельной отмены истёк. Для отмены обратитесь к владельцу."
    if until == start:
        return "Отменить можно до начала сеанса."
    return "Отменить можно до " + stamp(until) + " включительно."


def describe(event, slot, until):
    return f"{event.name}\n{stamp(slot.starts_at)}\n{deadline(slot.starts_at, until)}"


def pages(entries, action, page):
    page = min(page, max(0, (len(entries) - 1) // PAGE))
    buttons = entries[page * PAGE : (page + 1) * PAGE]
    if page:
        buttons.append(("‹ Ранее", [*action, page - 1]))
    if (page + 1) * PAGE < len(entries):
        buttons.append(("Далее ›", [*action, page + 1]))
    return buttons


class Dialog:
    def __init__(self, db, uid, state):
        self.db = db
        self.uid = uid
        self.state = state

    def show(self, text, buttons, **data):
        keys = {token_urlsafe(12): (title, action) for title, action in buttons}
        self.state = {**data, "keys": keys}
        return {
            "text": text,
            "reply_markup": {
                "inline_keyboard": [
                    [{"text": title[:64], "callback_data": key}] for key, (title, _) in keys.items()
                ]
            },
        }

    def home(self):
        return self.show("Выберите действие.", MENU)

    def receive(self, text, key):
        if key:
            choice = self.state.get("keys", {}).get(key)
            if not choice:
                if key == self.state.get("last_key"):
                    return self.receipt(self.state["last_id"], key)
                return {
                    "text": "Кнопка уже не действует. Используйте последнее сообщение или /start."
                }
            action, *args = choice[1]
            return getattr(self, "do_" + action)(key, *args)
        if text == "/start" or text.startswith("/start "):
            return self.home()
        if text in ("📋 Мои записи", "Мои записи"):
            return self.do_mine(None)
        if text in ("📅 Записаться", "Записаться"):
            return self.do_events(None)
        if self.state.get("question"):
            return self.answer(text)
        return self.home()

    def do_home(self, key):
        return self.home()

    def do_events(self, key, page=0):
        names = {e.id: e.name for _, e, _ in schedule.free_slots(self.db)}
        choices = [(name, ["dates", eid]) for eid, name in names.items()]
        return self.show(
            "Выберите событие." if names else "Пока нет свободных мест.",
            pages(choices, ["events"], page) + [HOME],
        )

    def do_dates(self, key, eid, page=0):
        rows = schedule.free_slots(self.db, eid)
        dates = dict.fromkeys(s.starts_at.astimezone(schedule.MSK).date() for s, _, _ in rows)
        options = [(d.strftime("%d.%m.%Y"), ["times", eid, d.isoformat()]) for d in dates]
        title = rows[0][1].name + "\nВыберите дату (МСК)." if rows else "Свободных мест больше нет."
        return self.show(title, pages(options, ["dates", eid], page) + [("Назад", ["events"])])

    def do_times(self, key, eid, day, page=0):
        times = []
        for slot, _, free in schedule.free_slots(self.db, eid):
            start = slot.starts_at.astimezone(schedule.MSK)
            if start.date().isoformat() == day:
                times.append((f"{start:%H:%M} · свободно {free}", ["choose", slot.id]))
        return self.show(
            "Выберите время (МСК)." if times else "На эту дату мест уже нет.",
            pages(times, ["times", eid, day], page) + [("Назад", ["dates", eid])],
        )

    def unavailable(self):
        return self.show("Это время уже недоступно. Выберите другой сеанс.", MENU)

    def do_choose(self, key, sid, notice=""):
        slot = self.db.get(Slot, sid)
        if not slot or not slot.open or slot.starts_at <= schedule.now():
            return self.unavailable()
        event = self.db.get(Event, slot.event_id)
        client = booking.card(self.db, self.uid)
        if client:
            prior = self.db.scalar(
                select(Booking).where(
                    Booking.client_id == client.id,
                    Booking.session_id == sid,
                    Booking.status == "active",
                )
            )
            if prior:
                return self.receipt(prior.id, key)
        if schedule.occupancy(self.db, [sid]).get(sid, 0) >= slot.capacity:
            return self.unavailable()
        original = booking.contacts(client, event)
        draft = {
            "slot": sid,
            "event": event.id,
            "version": event.settings_version,
            "original": original,
            "values": {k: v for k, v in original.items() if v},
        }
        if event.fields:
            notice += "Данные анкеты нужны команде для оформления записи и связи с вами.\n\n"
        return self.prompt(draft, notice)

    def prompt(self, draft, notice=""):
        event = self.db.get(Event, draft["event"])
        slot = self.db.get(Slot, draft["slot"])
        if not slot.open or slot.starts_at <= schedule.now():
            return self.unavailable()
        if event.settings_version != draft["version"]:
            return self.do_choose(None, slot.id, "Условия изменились. Проверьте анкету заново.\n")
        back = (
            "Назад",
            ["times", event.id, slot.starts_at.astimezone(schedule.MSK).date().isoformat()],
        )
        summary = []
        for field in event.fields:
            k = field["key"]
            if k not in draft["values"]:
                options = [] if field["required"] else [("Пропустить", ["skip"])]
                return self.show(
                    notice
                    + f"{event.name} · {stamp(slot.starts_at)}\n"
                    + field["label"]
                    + "\nВведите ответ сообщением.",
                    options + [back],
                    draft=draft,
                    question=k,
                )
            summary.append(field["label"] + " — " + (draft["values"][k] or "пропущено"))
        until = booking.offset(slot.starts_at, event.cancel_before_minutes)
        body = describe(event, slot, until)
        return self.show(
            notice + "Проверьте запись\n" + body + "\n" + "\n".join(summary),
            [("Подтвердить", ["confirm"]), back],
            draft=draft,
        )

    def answer(self, text):
        draft = self.state["draft"]
        k = self.state["question"]
        try:
            draft["values"][k] = booking.normalize(k, text)
        except ValueError as exc:
            return self.prompt(draft, str(exc) + "\n")
        return self.prompt(draft)

    def do_skip(self, key):
        draft = self.state["draft"]
        draft["values"][self.state["question"]] = None
        return self.prompt(draft)

    def do_confirm(self, key):
        draft = self.state["draft"]
        status, row = booking.confirm(self.db, self.uid, draft)
        if status == "changed":
            return self.do_choose(
                None, draft["slot"], "Анкета или контакты изменились. Проверьте данные заново.\n"
            )
        if not row:
            return self.unavailable()
        return self.receipt(row.id, key)

    def receipt(self, bid, key):
        row = self.db.scalar(
            select(Booking)
            .join(Client)
            .where(Booking.id == bid, Client.telegram_user_id == self.uid)
        )
        if not row:
            return self.home()
        slot = self.db.get(Slot, row.session_id)
        event = self.db.get(Event, slot.event_id)
        if row.status == "cancelled":
            text = "Запись отменена.\n" + event.name + " · " + stamp(slot.starts_at)
        elif row.status == "active" and slot.starts_at > schedule.now():
            text = "Запись подтверждена!\n" + describe(event, slot, row.cancel_until)
        else:
            text = "Сеанс уже начался или завершился."
        return self.show(text, MENU, last_key=key, last_id=bid)

    def do_mine(self, key, page=0):
        rows = booking.mine(self.db, self.uid)
        if not rows:
            return self.show("Будущих записей нет.", MENU)
        page = min(page, (len(rows) - 1) // PAGE)
        shown = rows[page * PAGE : (page + 1) * PAGE]
        descriptions = []
        buttons = []
        for n, (row, slot, event) in enumerate(shown, 1):
            descriptions.append(f"{n}. " + describe(event, slot, row.cancel_until))
            if booking.may_cancel(row, slot, schedule.now()):
                buttons.append((f"Отменить №{n}", ["ask", row.id, row.assignment_version]))
        if page:
            buttons.append(("‹ Ранее", ["mine", page - 1]))
        if len(rows) > (page + 1) * PAGE:
            buttons.append(("Далее ›", ["mine", page + 1]))
        return self.show("Мои записи\n\n" + "\n\n".join(descriptions), buttons + [HOME])

    def do_ask(self, key, bid, version):
        for row, slot, event in booking.mine(self.db, self.uid):
            if row.id == bid and row.assignment_version == version:
                if not booking.may_cancel(row, slot, schedule.now()):
                    return self.show(deadline(slot.starts_at, row.cancel_until), MENU)
                return self.show(
                    "Отменить запись?\n" + describe(event, slot, row.cancel_until),
                    [("Подтвердить отмену", ["cancel", bid, version]), ("Назад", ["mine"])],
                )
        return self.show("Запись изменилась. Откройте список заново.", MENU)

    def do_cancel(self, key, bid, version):
        result = booking.cancel(self.db, bid, version, uid=self.uid)
        if result == "cancelled":
            return self.receipt(bid, key)
        if result == "late":
            return self.show("Срок отмены истёк. Обратитесь к владельцу.", MENU)
        return self.show("Запись недоступна или перенесена. Проверьте список.", MENU)
