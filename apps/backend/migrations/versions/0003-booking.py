"""Диалоги, защита от повторов и планирование напоминаний."""

from alembic import op

revision = "0003"
down_revision = "0002"


def upgrade():
    op.execute("""CREATE TABLE telegram_dialogs (
        user_id bigint PRIMARY KEY, state jsonb NOT NULL,
        expires_at timestamptz NOT NULL
    )""")
    op.execute("CREATE INDEX ix_telegram_dialogs_expires_at ON telegram_dialogs(expires_at)")
    op.execute("CREATE TABLE telegram_updates (update_id bigint PRIMARY KEY)")
    op.execute("""CREATE TABLE reminders (
        booking_id integer NOT NULL REFERENCES bookings(id),
        assignment_version integer NOT NULL,
        due_at timestamptz NOT NULL, state text NOT NULL,
        PRIMARY KEY (booking_id, assignment_version)
    )""")
    op.execute("CREATE INDEX ix_reminders_due_at ON reminders(due_at)")


def downgrade():
    for table in ("reminders", "telegram_updates", "telegram_dialogs"):
        op.drop_table(table)
