from datetime import UTC, datetime

import pytest
from openpyxl import load_workbook
from starlette.datastructures import QueryParams

from apps.backend import schedule
from apps.backend.routes.reports import period, workbook
from apps.backend.web import Problem


@pytest.mark.parametrize(
    "query",
    [
        "from=2026-01-01",
        "to=2026-01-01",
        "from=&to=",
        "from=20260201&to=2026-02-02",
        "from=2026-02-29&to=2026-03-01",
        "from=2026-03-01&to=2026-02-01",
        "from=2026-01-01&from=2026-01-02&to=2026-01-02",
    ],
)
def test_bad_period(query):
    with pytest.raises(Problem) as exc:
        period(QueryParams(query))
    assert exc.value.status == 400


def test_moscow_midnight(monkeypatch):
    monkeypatch.setattr(schedule, "now", lambda: datetime(2031, 3, 9, 21, tzinfo=UTC))
    first, last = period(QueryParams())
    assert first == last and first.isoformat() == "2031-03-10"


def test_text_cells():
    stream, count = workbook([(7, "=1+2", "00123", None), (8, "#REF!", None, None)])
    assert count == 2
    sheet = load_workbook(stream).active
    assert sheet["B2"].data_type == sheet["B3"].data_type == "s"
    assert sheet["C2"].value == "00123" and sheet["D2"].value is None
