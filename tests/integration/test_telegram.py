from datetime import datetime, timedelta
from secrets import token_urlsafe

import pytest
from sqlalchemy import insert, select, update

from apps.backend import schedule, telegram
from apps.backend.models import Booking, Client, Event, Reminder, Slot, TelegramDialog

from .helpers import browser, login

PATH = "/telegram/webhook"


class Chat:
    def __init__(self, secret):
        self.http = browser()
        self.headers = {"X-Telegram-Bot-Api-Secret-Token": secret}
        self.sent = []
        self.number = 0
        self.fail = False
        self.mid = 0
        self.deleted = False
        self.toast = None

    def send(self, method, payload):
        if method in ("sendMessage", "editMessageText"):
            if self.fail:
                raise telegram.DeliveryError
            if method == "sendMessage":
                self.mid += 1
            else:
                assert payload["message_id"] == self.mid
                if self.deleted:
                    self.deleted = False
                    raise telegram.EditUnavailable
            self.sent.append(payload)
            return {"message_id": self.mid}
        else:
            assert method == "answerCallbackQuery"
            self.toast = payload.get("text")

    def update(self, text=None, key=None, uid=1001):
        self.number += 1
        msg = {"chat": {"type": "private", "id": uid}, "from": {"id": uid}, "text": text}
        if key:
            msg["message_id"] = self.mid
            return {
                "update_id": self.number,
                "callback_query": {
                    "id": str(self.number),
                    "from": msg["from"],
                    "message": msg,
                    "data": key,
                },
            }
        return {"update_id": self.number, "message": msg}

    def post(self, data, status=200):
        self.toast = None
        response = self.http.post(PATH, json=data, headers=self.headers)
        assert response.status_code == status
        return self.toast or (self.sent[-1]["text"] if self.sent else "")

    def text(self, value):
        return self.post(self.update(text=value))

    def key(self, title):
        buttons = self.sent[-1]["reply_markup"]["inline_keyboard"]
        return next(b["callback_data"] for row in buttons for b in row if title in b["text"])

    def press(self, title):
        return self.post(self.update(key=self.key(title)))

    def choose(self, time="15:00"):
        self.text("/start")
        self.press("Записаться")
        self.press("Мастерская")
        self.press("10 марта")
        return self.press(time)


@pytest.fixture
def chat(team, monkeypatch):
    conn, _ = team
    secret = token_urlsafe()
    monkeypatch.setenv("TELEGRAM_WEBHOOK_SECRET", secret)
    monkeypatch.setenv("TELEGRAM_BOT_TOKEN", token_urlsafe())
    c = Chat(secret)
    monkeypatch.setattr(telegram, "call", c.send)
    c.now = datetime(2031, 3, 10, 12, tzinfo=schedule.MSK)
    monkeypatch.setattr(schedule, "now", lambda: c.now)
    fields = [
        {"key": "phone", "label": "Телефон", "required": True},
        {"key": "email", "label": "Почта", "required": False},
    ]
    c.eid = conn.scalar(
        insert(Event)
        .values(name="Мастерская", fields=fields, cancel_before_minutes=60, reminder_minutes=30)
        .returning(Event.id)
    )
    for hour in [11, 14, 15, 16]:
        conn.execute(
            insert(Slot).values(
                event_id=c.eid, starts_at=c.now.replace(hour=hour), capacity=2, open=hour != 14
            )
        )
    return c


def complete(chat):
    assert "Телефон" in chat.choose()
    assert "кодом страны" in chat.text("555")
    assert "Почта" in chat.text("+0 (000) 000-00-00")
    assert "14:00" in chat.press("Пропустить")
    return chat.key("Подтвердить")


def test_webhook_identity(chat):
    assert chat.http.post(PATH, json={}).status_code == 403
    chat.post({}, 400)
    malformed = chat.update("/start")
    malformed["message"]["chat"]["id"] = 1
    chat.post(malformed, 400)
    group = chat.update("/start")
    group["message"]["chat"]["type"] = "group"
    chat.post(group)
    assert not chat.sent
    chat.text("/start")
    chat.press("Записаться")
    chat.press("Мастерская")
    chat.press("10 марта")
    buttons = str(chat.sent[-1]["reply_markup"])
    assert (
        "15:00" in buttons
        and "16:00" in buttons
        and "11:00" not in buttons
        and "14:00" not in buttons
    )


def test_calendar_and_bot_capacity(team, chat):
    conn, password = team
    chat.post(chat.update(key=complete(chat)))
    owner = login("lead", password)
    url = "/schedule?day=2031-03-10"
    html = owner.get(url).text
    assert 'value="1" max="2"></progress>' in html
    assert "Занято 1 из 2" in html and "Приём закрыт" in html
    chat.text("/start")
    chat.press("Записаться")
    chat.press("Мастерская")
    screen = chat.press("10 марта")
    assert "<b>Мастерская</b>\nШаг 3 из 5" in screen
    assert "Выберите время · МСК" in screen
    assert chat.key("15:00 · 1 место")
    conn.execute(update(Slot).where(Slot.starts_at == chat.now.replace(hour=15)).values(capacity=1))
    html = owner.get(url).text
    assert 'class="slot full"' in html and "Мест нет" in html
    chat.press("Назад")
    chat.press("10 марта")
    assert "15:00" not in str(chat.sent[-1]["reply_markup"])


def test_full_dialog_and_delivery_retry(team, chat):
    conn, password = team
    key = complete(chat)
    assert not conn.scalar(select(Client.id))
    data = chat.update(key=key)
    chat.fail = True
    chat.post(data, 500)
    assert conn.scalar(select(Booking.id))
    chat.fail = False
    assert "подтверждена" in chat.post(data)
    count = len(chat.sent)
    chat.post(data)
    assert len(chat.sent) == count
    assert "подтверждена" in chat.post(chat.update(key=key))
    assert "подтверждена" in chat.choose()
    assert len(conn.scalars(select(Booking.id)).all()) == 1
    state = conn.scalar(select(TelegramDialog.state))
    assert "draft" not in state and "000000" not in str(state)
    assert conn.scalar(select(Reminder.state)) == "pending"
    owner = login("lead", password)
    html = owner.get("/schedule?day=2031-03-10").text
    assert "Участники" not in html and "+00000000000" not in html
    assert "+00000000000" in owner.get("/bookings?day=2031-03-10").text
    assert browser().get("/schedule").status_code == 403
    assert "Почта" in chat.choose("16:00")
    chat.press("Пропустить")
    chat.press("Подтвердить")
    chat.press("Мои записи")
    listing = str(chat.sent[-1]["reply_markup"])
    assert "15:00" in listing and "16:00" in listing
    assert len(conn.scalars(select(Client.id)).all()) == 1
    assert "16:00" in chat.press("16:00")
    chat.press("Отменить")
    assert "16:00" in chat.press("Оставить")
    chat.press("Назад")
    chat.press("16:00")
    chat.press("Отменить")
    chat.press("Подтвердить отмену")
    assert conn.scalars(select(Booking.status).order_by(Booking.id)).all() == [
        "active",
        "cancelled",
    ]
    chat.press("В меню")
    assert chat.mid == 3


@pytest.mark.parametrize("seconds,expected", [(0, "cancelled"), (1, "active")])
def test_cancel(team, chat, seconds, expected):
    conn, _ = team
    original = complete(chat)
    chat.press("Подтвердить")
    chat.press("Мои записи")
    chat.press("15:00")
    chat.press("Отменить")
    key = chat.key("Подтвердить отмену")
    assert "не действует" in chat.post(chat.update(key=key, uid=2002))
    assert conn.scalar(select(Booking.status)) == "active"
    chat.now = chat.now.replace(hour=14, second=seconds)
    msg = chat.post(chat.update(key=key))
    assert ("истёк" if seconds else "отменена") in msg
    chat.post(chat.update(key=key))
    chat.post(chat.update(key=original))
    assert conn.scalars(select(Booking.status)).all() == [expected]
    assert conn.scalar(select(Reminder.state)) == ("pending" if seconds else "skipped")


def test_changed_form_and_contacts(team, chat):
    conn, _ = team
    complete(chat)
    chat.press("Подтвердить")
    original = conn.scalar(select(Booking.cancel_until))
    chat.choose("16:00")
    chat.press("Пропустить")
    conn.execute(
        update(Event).values(
            settings_version=2,
            cancel_before_minutes=120,
            fields=[
                {"key": "phone", "label": "Телефон", "required": True},
                {"key": "custom", "label": "Уровень", "required": True},
            ],
        )
    )
    assert "Уровень" in chat.press("Подтвердить")
    assert "непустой" in chat.text("   ")
    assert "Начальный" in chat.text("Начальный")
    conn.execute(update(Client).values(phone="+00000000001"))
    reply = chat.press("Подтвердить")
    assert "изменились" in reply
    assert "+00000000001" in chat.text("Средний")
    chat.press("Подтвердить")
    rows = conn.execute(select(Booking.answers, Booking.cancel_until).order_by(Booking.id)).all()
    assert rows[0] == ([], original)
    assert rows[1].answers[0]["value"] == "Средний"
    assert rows[1].cancel_until == chat.now.replace(hour=14)


def test_stale_and_reset(team, chat):
    conn, _ = team
    key = complete(chat)
    chat.text("/start")
    assert "не действует" in chat.post(chat.update(key=key))
    complete(chat)
    conn.execute(update(Slot).values(open=False))
    assert "недоступно" in chat.press("Подтвердить")
    assert not conn.scalar(select(Client.id))
    assert "нет свободных" in chat.press("Записаться")
    conn.execute(update(Slot).values(open=True))
    key = complete(chat)
    chat.now += timedelta(days=1)
    assert "не действует" in chat.post(chat.update(key=key))
    assert not conn.scalar(select(Booking.id))


def test_polling_with_stub(chat, monkeypatch):
    # Проверяем тот же адаптер без регистрации внешнего вебхука.
    calls = []

    def fake(method, payload):
        calls.append((method, payload))
        if method == "getWebhookInfo":
            return {"url": ""}
        if method == "getMe":
            return {"username": "test_bot"}
        if method == "getUpdates":
            if "offset" in payload:
                raise KeyboardInterrupt
            return [chat.update("/start", uid=4242)]
        return chat.send(method, payload)

    monkeypatch.setattr(telegram, "call", fake)
    with pytest.raises(KeyboardInterrupt):
        telegram.poll()
    assert chat.key("Записаться")
    assert calls[-1][1]["offset"] == 2
    with telegram.Session(telegram.engine) as db, db.begin():
        db.delete(db.get(TelegramDialog, 4242))
        db.delete(db.get(telegram.TelegramUpdate, 1))


def test_no_polling_over_webhook(monkeypatch):
    monkeypatch.setenv("TELEGRAM_BOT_TOKEN", token_urlsafe())
    monkeypatch.setattr(telegram, "call", lambda *_: {"url": "https://example.invalid"})
    with pytest.raises(SystemExit, match="вебхук"):
        telegram.poll()


def test_back_and_optional_skip(chat, team):
    conn, _ = team
    chat.choose()
    chat.text("+00000000000")
    assert "+00000000000" in chat.press("Назад")
    assert "Выберите время" in chat.press("Назад")
    assert "Почта" in chat.press("15:00")
    assert "Проверьте адрес" in chat.text("bad@")
    chat.press("Пропустить")
    chat.now = chat.now.replace(hour=14, minute=45)
    assert "истёк" in chat.press("Подтвердить")
    assert not conn.scalar(select(Reminder.booking_id))


def test_edit_and_change_slot(chat):
    chat.choose()
    chat.text("+00000000000")
    chat.text("test@example.invalid")
    assert "test@example.invalid" in chat.press("Назад")
    chat.press("Назад")
    assert "кодом страны" in chat.text("no")
    summary = chat.text("+00000000001")
    assert "test@example.invalid" in summary and "+00000000001" in summary
    chat.press("Назад")
    chat.press("Назад")
    chat.press("Назад")
    question = chat.press("16:00")
    assert "Телефон" in question and "+00000000001" not in question


def test_start_replaces_active_menu(team, chat):
    conn, _ = team
    chat.choose()
    assert "question" in conn.scalar(select(TelegramDialog.state))
    chat.text("/start")
    assert chat.mid == 2
    assert "draft" not in conn.scalar(select(TelegramDialog.state))
    stale = chat.update(key=chat.key("Записаться"))
    for mid, command in enumerate(("/start", "/start link"), 3):
        update = chat.update(command)
        assert "Добро пожаловать" in chat.post(update)
        assert chat.mid == mid
        state = conn.scalar(select(TelegramDialog.state))
        assert "draft" not in state and "question" not in state
        count = len(chat.sent)
        chat.post(update)
        assert len(chat.sent) == count
    assert "не действует" in chat.post(stale)
    chat.press("Записаться")
    chat.press("В меню")
    assert chat.mid == 4


def test_restore_and_late_retry(chat):
    chat.text("/start")
    stale = chat.update(key=chat.key("Записаться"))
    chat.deleted = True
    chat.text("Записаться")
    chat.press("В меню")
    assert chat.mid == 2
    count = len(chat.sent)
    assert "не действует" in chat.post(stale)
    assert len(chat.sent) == count
    failed = chat.update(key=chat.key("Записаться"))
    chat.fail = True
    chat.post(failed, 500)
    chat.fail = False
    home = chat.text("/start")
    assert chat.post(failed) == home
    assert len(chat.sent) == count + 1 and chat.mid == 3


def test_date_pages_no_fields(team, chat):
    conn, _ = team
    conn.execute(update(Event).values(fields=[]))
    for day in range(1, 10):
        conn.execute(
            insert(Slot).values(
                event_id=chat.eid, starts_at=chat.now + timedelta(days=day), capacity=21, open=True
            )
        )
    chat.text("/start")
    chat.press("Записаться")
    chat.press("Мастерская")
    assert "2 из 2" in chat.press("Далее")
    assert "Шаг 3 из 4" in chat.press("19 марта")
    assert "Шаг 4 из 4" in chat.press("21 место")
    chat.press("Назад")
    assert "2 из 2" in chat.press("Назад")
    assert chat.key("19 марта")


def test_long_summary(team, chat):
    conn, _ = team
    conn.execute(
        update(Event).values(
            name="Мастерская <&>", fields=[{"label": "<Текст>", "key": "custom", "required": True}]
        )
    )
    assert "&lt;Текст&gt;" in chat.choose()
    answer = "<&>" * 1100
    first = chat.text(answer)
    assert "&lt;&amp;&gt;" in first and "Подтвердить" not in str(chat.sent[-1]["reply_markup"])
    chat.press("Далее")
    assert chat.press("Ранее") == first
    chat.press("Далее")
    chat.press("Далее")
    chat.press("Подтвердить")
    assert conn.scalar(select(Booking.answers))[0]["value"] == answer
    assert chat.mid == 1


def test_old_format_and_foreign_message(team, chat):
    conn, _ = team
    conn.execute(
        insert(TelegramDialog).values(
            user_id=1001,
            state={"keys": {"legacy": ["name", ["events"]]}},
            expires_at=chat.now + timedelta(days=1),
        )
    )
    assert "/start" in chat.post(chat.update(key="legacy"))
    assert not chat.sent
    chat.text("/start")
    wrong = chat.update(key=chat.key("Записаться"))
    wrong["callback_query"]["message"]["message_id"] = 202
    assert "не действует" in chat.post(wrong)
    assert len(chat.sent) == 1
    assert "Выберите событие" in chat.press("Записаться")
    chat.now += timedelta(days=1)
    chat.text("/start")
    assert chat.mid == 2
