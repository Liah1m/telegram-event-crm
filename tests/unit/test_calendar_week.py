from datetime import UTC, datetime

from apps.backend.calendar_week import group_slots
from apps.backend.models import Slot


def test_moscow_midnight():
    start = datetime(2031, 3, 9, 21, tzinfo=UTC)
    slot = Slot(id=2, starts_at=start, capacity=8, open=True)
    grid = group_slots([start.date().replace(day=10)], [slot], {2: 5}, start)
    (entry,) = grid["2031-03-10"]
    assert entry["time"] == "00:00" and entry["past"]
    assert entry["used"] == 5 and entry["capacity"] == 8
