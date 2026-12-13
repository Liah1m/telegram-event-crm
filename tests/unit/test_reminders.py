from datetime import datetime
from unittest.mock import Mock

import pytest

from apps.backend import reminders, schedule, telegram


@pytest.mark.parametrize(
    "status,outcome", [(200, "sent"), (403, "failed"), (429, "failed"), (502, "unknown")]
)
def test_telegram_outcome(monkeypatch, status, outcome):
    monkeypatch.setenv("TELEGRAM_BOT_TOKEN", "stub")
    connection = Mock()
    monkeypatch.setattr(telegram, "HTTPSConnection", lambda *a, **kw: connection)
    response = connection.getresponse.return_value
    response.status = status
    response.read.return_value = '{"ok":true,"result":{}}' if status == 200 else '{"ok":false}'
    assert (
        reminders.notify(42, "Мастерская", datetime(2031, 3, 10, 15, tzinfo=schedule.MSK))
        == outcome
    )
    connection.request.assert_called_once()
    connection.close.assert_called_once()
