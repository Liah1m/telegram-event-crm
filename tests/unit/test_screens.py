from html import unescape
from unittest.mock import Mock

import pytest

from apps.backend import screens, telegram


@pytest.mark.parametrize("text,new", [("/start", True), ("/start link", True), ("/starter", False)])
def test_start_delivery(monkeypatch, text, new):
    send = Mock(return_value={"message_id": 43})
    monkeypatch.setattr(telegram, "call", send)
    db = Mock()
    dialog = db.get.return_value
    dialog.expires_at = telegram.schedule.now() + telegram.timedelta(hours=1)
    dialog.state = {"ui": 4, "message_id": 42}
    telegram.prepare(db, 1, 1001, text, None)
    telegram.deliver(1001, dialog.state["pending"], dialog.state["message_id"])
    assert send.call_args.args[0] == ("sendMessage" if new else "editMessageText")


def test_places():
    assert [screens.places(n) for n in (1, 2, 5, 11, 14, 21, 102, 111)] == [
        "1 место",
        "2 места",
        "5 мест",
        "11 мест",
        "14 мест",
        "21 место",
        "102 места",
        "111 мест",
    ]


def test_split_before_escape():
    value = "🍎<&>" * 1024
    pages = screens.summary_pages([value])
    assert "".join(unescape(page) for page in pages) == value
    assert all("<" not in p and ">" not in p for p in pages)


@pytest.mark.parametrize(
    "reason,expected",
    [
        ("message is not modified", 42),
        ("message to edit not found", 43),
        ("message can't be edited", 43),
    ],
)
def test_http_edit(monkeypatch, reason, expected):
    connection = Mock()
    monkeypatch.setenv("TELEGRAM_BOT_TOKEN", "stub")
    monkeypatch.setattr(telegram, "HTTPSConnection", lambda *a, **kw: connection)
    error = Mock(status=400)
    error.read.return_value = telegram.json.dumps(
        {"ok": False, "description": "Bad Request: " + reason}
    )
    sent = Mock(status=200)
    sent.read.return_value = '{"ok":true,"result":{"message_id":43}}'
    connection.getresponse.side_effect = [error, sent]
    assert telegram.deliver(1001, {"text": "Меню"}, 42) == expected
    methods = [c.args[1].split("/")[-1] for c in connection.request.call_args_list]
    assert methods == (
        ["editMessageText"] if expected == 42 else ["editMessageText", "sendMessage"]
    )
