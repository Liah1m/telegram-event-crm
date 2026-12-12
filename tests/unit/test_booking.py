from datetime import datetime, timedelta
from types import SimpleNamespace

import pytest

from apps.backend import booking, schedule


@pytest.mark.parametrize(
    ("key", "value"),
    [
        ("full_name", "  "),
        ("phone", "123456789"),
        ("phone", "+" + "5" * 16),
        ("email", "a@b"),
        ("email", "a@@b.c"),
        ("custom", " "),
    ],
)
def test_validation(key, value):
    with pytest.raises(ValueError):
        booking.normalize(key, value)


def test_phone():
    assert booking.normalize("phone", "+0 (000) 000-00-00") == "+00000000000"


def test_deadline():
    start = datetime(2031, 1, 1, 15, tzinfo=schedule.MSK)
    slot = SimpleNamespace(starts_at=start)
    row = SimpleNamespace(status="active", cancel_until=booking.offset(start, 60))
    assert booking.may_cancel(row, slot, row.cancel_until)
    assert booking.may_cancel(row, slot, row.cancel_until - timedelta(seconds=1))
    assert not booking.may_cancel(row, slot, row.cancel_until + timedelta(seconds=1))
    row.cancel_until = start
    assert booking.may_cancel(row, slot, start - timedelta(microseconds=1))
    assert not booking.may_cancel(row, slot, start)
