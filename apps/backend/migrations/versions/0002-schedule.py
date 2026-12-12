"""События, сеансы и источник занятости."""

from alembic import op

revision = "0002"
down_revision = "0001"


def upgrade():
    op.execute("""CREATE TABLE events (
        id serial PRIMARY KEY,
        name text NOT NULL CHECK (btrim(name) <> ''),
        fields jsonb NOT NULL,
        cancel_before_minutes integer NOT NULL CHECK (cancel_before_minutes >= 0),
        reminder_minutes integer CHECK (reminder_minutes > 0),
        settings_version integer NOT NULL,
        revision integer NOT NULL
    )""")
    op.execute("""CREATE TABLE slots (
        id serial PRIMARY KEY,
        event_id integer NOT NULL REFERENCES events(id),
        starts_at timestamptz NOT NULL,
        capacity integer NOT NULL CHECK (capacity > 0),
        open boolean NOT NULL,
        UNIQUE (event_id, starts_at)
    )""")
    op.execute("""CREATE TABLE clients (
        id serial PRIMARY KEY, telegram_user_id bigint UNIQUE,
        full_name text, phone text, email text
    )""")
    op.execute("""CREATE TABLE bookings (
        id serial PRIMARY KEY,
        session_id integer NOT NULL REFERENCES slots(id),
        client_id integer NOT NULL REFERENCES clients(id),
        cancel_until timestamptz NOT NULL, settings_version integer NOT NULL,
        assignment_version integer NOT NULL,
        status text NOT NULL CHECK (status IN ('active','cancelled','attended','no_show')),
        source text NOT NULL CHECK (source IN ('web','telegram')),
        answers jsonb NOT NULL
    )""")
    op.execute("CREATE INDEX ix_bookings_session_id ON bookings(session_id)")
    op.execute(
        "CREATE UNIQUE INDEX one_active_booking ON bookings(session_id,client_id) WHERE status = 'active'"
    )


def downgrade():
    for table in ("bookings", "clients", "slots", "events"):
        op.drop_table(table)
