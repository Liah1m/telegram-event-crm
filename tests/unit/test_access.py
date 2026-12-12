import pytest

from apps.backend.access import PERMISSIONS, allowed
from apps.backend.models import Account


@pytest.mark.parametrize("role", ["owner", "admin", "employee"])
def test_permissions(role):
    user = Account(role=role, active=True)
    expected = {
        "schedule.read",
        "clients.read",
        "clients.edit",
        "statistics.read",
        "bookings.create",
        "bookings.move",
        "bookings.cancel",
        "bookings.attendance",
    }
    if role in {"admin", "owner"}:
        expected.update({"events.manage", "schedule.manage"})
    if role == "owner":
        expected.update(
            {"audit.read", "clients.export", "team.read", "team.create", "team.role", "team.status"}
        )
    assert {key for key in PERMISSIONS if allowed(user, key)} == expected
    assert not allowed(user, "unknown")
    user.active = False
    assert not any(allowed(user, key) for key in PERMISSIONS)
