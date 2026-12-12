"""Диалог в личном чате. Клиенту передаются только одноразовые ключи кнопок."""

from secrets import token_urlsafe

from sqlalchemy import select

from . import booking, schedule
from .models import Booking, Client, Event, Slot
from .screens import (
    BOOK,
    END,
    HOME,
    MENU,
    PAGE,
    arrows,
    date_label,
    deadline,
    describe,
    nav,
    places,
    safe,
    short,
    stamp,
    step,
    summary_pages,
)


class Dialog:
    def __init__(self, db, uid, state):
        self.db = db
        self.uid = uid
        self.state = state

    def show(self, text, rows, **data):
        keys = {}
        keyboard = []
        for row in rows:
            buttons = []
            for title, action in row:
                key = token_urlsafe(12)
                keys[key] = action
                buttons.append({"text": short(title, 64), "callback_data": key})
            keyboard.append(buttons)
        self.state = {**data, "keys": keys}
        return {
            "text": text,
            "parse_mode": "HTML",
            "link_preview_options": {"is_disabled": True},
            "reply_markup": {"inline_keyboard": keyboard},
        }

    def home(self):
        return self.show(
            "<b>Добро пожаловать!</b>\n\nЗдесь можно выбрать время или проверить свои записи.", MENU
        )

    def receive(self, text, key):
        if key:
            choice = self.state.get("keys", {}).get(key)
            if not choice:
                return None
            action, *args = choice
            return getattr(self, "do_" + action)(key, *args)
        if text == "/start" or text.startswith("/start "):
            return self.home()
        if self.state.get("question"):
            return self.answer(text)
        if text in ("📋 Мои записи", "Мои записи"):
            return self.do_mine(None)
        if text in ("📅 Записаться", "Записаться"):
            return self.do_events(None)
        return self.home()

    def do_home(self, key):
        return self.home()

    def listing(self, title, entries, action, page, back, columns=1, **data):
        count = max(1, (len(entries) + PAGE - 1) // PAGE)
        page = min(page, count - 1)
        if count > 1:
            title += f"\n\nСтраница {page + 1} из {count}"
        choices = [
            (label, [*target, page]) for label, target in entries[page * PAGE : (page + 1) * PAGE]
        ]
        rows = [choices[i : i + columns] for i in range(0, len(choices), columns)]
        return self.show(title, rows + arrows(action, page, count) + [nav(back)], **data)

    def do_events(self, key, page=0):
        names = {e.id: e.name for _, e, _ in schedule.free_slots(self.db)}
        choices = [(name, ["dates", eid]) for eid, name in names.items()]
        title = "<b>Шаг 1 · Выберите событие</b>" if names else "Пока нет свободных мест."
        return self.listing(title, choices, ["events"], page, ["home"])

    def do_dates(self, key, eid, events_page, page=0):
        rows = schedule.free_slots(self.db, eid)
        dates = dict.fromkeys(s.starts_at.astimezone(schedule.MSK).date() for s, _, _ in rows)
        options = [(date_label(d, True), ["times", eid, events_page, d.isoformat()]) for d in dates]
        title = step(rows[0][1], 2, "Выберите дату") if rows else "Свободных мест больше нет."
        return self.listing(
            title, options, ["dates", eid, events_page], page, ["events", events_page], 2
        )

    def do_times(self, key, eid, events_page, day, dates_page, page=0):
        times = []
        title = "На эту дату мест уже нет."
        path = ["times", eid, events_page, day, dates_page]
        for slot, event, free in schedule.free_slots(self.db, eid):
            start = slot.starts_at.astimezone(schedule.MSK)
            if start.date().isoformat() == day:
                title = (
                    step(event, 3, "Выберите время") + f"\n{date_label(start)} · МСК"
                    "\n\nСвободные места указаны рядом со временем."
                )
                times.append((f"{start:%H:%M} · {places(free)}", ["choose", slot.id, path]))
        return self.listing(
            title,
            times,
            path,
            page,
            ["dates", eid, events_page, dates_page],
            2,
            draft=self.state.get("draft"),
        )

    def unavailable(self):
        return self.show("Это время уже недоступно. Выберите другой сеанс.", END)

    def do_choose(self, key, sid, path, page, notice=""):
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
        previous = self.state.get("draft")
        if (
            not notice
            and previous
            and all(previous[k] == draft[k] for k in ("slot", "event", "version", "original"))
        ):
            draft = previous
        draft["back"] = [*path, page]
        return self.prompt(draft, notice=notice)

    def refresh(self, draft):
        *path, page = draft["back"]
        return self.do_choose(
            None,
            draft["slot"],
            path,
            page,
            "Анкета или контакты изменились. Проверьте данные заново.",
        )

    def do_question(self, key, index):
        return self.prompt(self.state["draft"], index)

    def do_summary(self, key, page):
        return self.prompt(self.state["draft"], page=page)

    def prompt(self, draft, index=None, notice="", page=0):
        event = self.db.get(Event, draft["event"])
        slot = self.db.get(Slot, draft["slot"])
        if not slot or not slot.open or slot.starts_at <= schedule.now():
            return self.unavailable()
        if event.settings_version != draft["version"]:
            return self.refresh(draft)
        fields = event.fields
        values = draft["values"]
        if index is None:
            index = next((i for i, f in enumerate(fields) if f["key"] not in values), len(fields))
        back = nav(["question", index - 1] if index else draft["back"])
        prefix = f"⚠️ {safe(notice)}\n\n" if notice else ""
        if index < len(fields):
            field = fields[index]
            k = field["key"]
            text = prefix + step(event, 4, "Анкета") + f"\n{stamp(slot.starts_at)}"
            text += "\n\nДанные нужны команде для оформления записи и связи с вами."
            text += f"\n\n<b>Вопрос {index + 1} из {len(fields)} · {safe(field['label'])}</b>"
            options = []
            if values.get(k):
                text += "\nВаш ответ — " + safe(values[k])
                options.append(("Оставить ответ", ["keep"]))
            if not field["required"]:
                options.append(("Пропустить", ["skip"]))
            text += "\nВведите ответ сообщением."
            return self.show(
                text, ([options] if options else []) + [back], draft=draft, question=k, index=index
            )

        parts = summary_pages(f"{f['label']} — {values[f['key']] or 'пропущено'}" for f in fields)
        until = booking.offset(slot.starts_at, event.cancel_before_minutes)
        text = prefix + step(event, 5 if fields else 4, "Проверьте запись")
        text += "\n" + stamp(slot.starts_at) + "\n\n" + deadline(slot.starts_at, until)
        if len(parts) > 1:
            text += f"\n\nСтраница {page + 1} из {len(parts)}"
        if parts[page]:
            text += "\n\n" + parts[page]
        rows = arrows(["summary"], page, len(parts))
        if page == len(parts) - 1:
            rows.insert(0, [("✅ Подтвердить запись", ["confirm"])])
        return self.show(text, rows + [back], draft=draft)

    def answer(self, text):
        draft = self.state["draft"]
        k = self.state["question"]
        try:
            draft["values"][k] = booking.normalize(k, text)
        except ValueError as exc:
            return self.prompt(draft, self.state["index"], str(exc))
        return self.prompt(draft)

    def do_keep(self, key):
        return self.prompt(self.state["draft"])

    def do_skip(self, key):
        draft = self.state["draft"]
        draft["values"][self.state["question"]] = None
        return self.prompt(draft)

    def do_confirm(self, key):
        draft = self.state["draft"]
        status, row = booking.confirm(self.db, self.uid, draft)
        if status == "changed":
            return self.refresh(draft)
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
            text = "<b>Запись отменена</b>\n\n" + safe(event.name) + " · " + stamp(slot.starts_at)
        elif row.status == "active" and slot.starts_at > schedule.now():
            text = "<b>✅ Запись подтверждена!</b>\n\n" + describe(event, slot, row.cancel_until)
        else:
            text = "Сеанс уже начался или завершился."
        return self.show(text, END, last_key=key, last_id=bid)

    def repeated_status(self):
        row = self.db.get(Booking, self.state["last_id"])
        if row and row.status == "cancelled":
            return "Запись отменена."
        if (
            row
            and row.status == "active"
            and self.db.get(Slot, row.session_id).starts_at > schedule.now()
        ):
            return "Запись уже подтверждена."
        return "Запись больше не активна."

    def do_mine(self, key, page=0):
        entries = []
        for row, slot, event in booking.mine(self.db, self.uid):
            start = slot.starts_at.astimezone(schedule.MSK)
            entries.append(
                (
                    f"{date_label(start, True)} · {start:%H:%M} · {event.name}",
                    ["detail", row.id, row.assignment_version],
                )
            )
        if not entries:
            return self.show("<b>📋 Мои записи</b>\n\nБудущих записей нет.", [[BOOK], [HOME]])
        return self.listing(
            "<b>📋 Мои записи</b>\n\nВыберите запись. Время указано по Москве.",
            entries,
            ["mine"],
            page,
            ["home"],
        )

    def do_detail(self, key, bid, version, page, ask=False):
        for row, slot, event in booking.mine(self.db, self.uid):
            if row.id != bid or row.assignment_version != version:
                continue
            body = describe(event, slot, row.cancel_until)
            buttons = []
            if booking.may_cancel(row, slot, schedule.now()):
                target = ["detail", bid, version, page]
                if ask:
                    return self.show(
                        "<b>Отменить запись?</b>\n\n" + body,
                        [
                            [("Оставить запись", target)],
                            [("Подтвердить отмену", ["cancel", bid, version])],
                            nav(target),
                        ],
                    )
                buttons.append([("Отменить запись", [*target, True])])
            return self.show("<b>📋 Ваша запись</b>\n\n" + body, buttons + [nav(["mine", page])])
        return self.show("Запись изменилась. Откройте список заново.", END)

    def do_cancel(self, key, bid, version):
        result = booking.cancel(self.db, bid, version, uid=self.uid)
        if result == "cancelled":
            return self.receipt(bid, key)
        if result == "late":
            return self.show("Срок отмены истёк. Обратитесь к владельцу.", END)
        return self.show("Запись недоступна или перенесена. Проверьте список.", END)
