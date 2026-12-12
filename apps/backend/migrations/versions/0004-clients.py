"""Повтор ручной записи и аудит переносов."""

import sqlalchemy as sa
from alembic import op

revision = "0004"
down_revision = "0003"


def upgrade():
    op.add_column("bookings", sa.Column("request_key", sa.String(64)))
    op.create_unique_constraint("bookings_request_key_key", "bookings", ["request_key"])
    op.add_column("audit_log", sa.Column("from_session_id", sa.Integer()))
    op.add_column("audit_log", sa.Column("to_session_id", sa.Integer()))


def downgrade():
    op.drop_column("audit_log", "to_session_id")
    op.drop_column("audit_log", "from_session_id")
    op.drop_constraint("bookings_request_key_key", "bookings", type_="unique")
    op.drop_column("bookings", "request_key")
