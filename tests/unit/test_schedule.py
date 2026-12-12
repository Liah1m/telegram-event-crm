from datetime import date

import pytest

from apps.backend.models import Event
from apps.backend.schedule import number, period_days, settings, starts


def test_periods():
    assert len(period_days(date(2032, 2, 7), "month")) == 29
    assert len(period_days(date(2031, 2, 7), "month")) == 28
    week = period_days(date(2031, 1, 1), "week")
    assert week[0].weekday() == 0 and week[-1].weekday() == 6 and len(week) == 7
    assert week[0].year == 2030
    assert starts(week[0], "10:30").isoformat().endswith("10:30:00+03:00")


@pytest.mark.parametrize("bad", [0, -1, "1.2", True, 2147483648])
def test_capacity(bad):
    with pytest.raises(ValueError):
        number(bad)


def test_question_keys():
    e = Event()
    settings(e, [{"label": "Вопрос", "required": True}], 0, None)
    key = e.fields[0]["key"]
    settings(e, [{"key": key, "label": "Уточнение", "required": False}], 60, 30)
    assert e.fields[0]["key"] == key
    for invalid in [
        e.fields * 2,
        [{"label": " ", "required": True}],
        [{"key": "invalid", "required": False}],
    ]:
        with pytest.raises(ValueError):
            settings(e, invalid, 0, None)
