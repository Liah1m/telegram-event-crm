"""Учётные записи, сессии и журнал."""

from alembic import op

revision = "0001"
down_revision = None


def upgrade():
    op.execute("""
        CREATE TABLE accounts (
            id serial PRIMARY KEY,
            login varchar(80) NOT NULL UNIQUE,
            password_hash text NOT NULL,
            role varchar(12) NOT NULL CHECK (role IN ('owner','admin','employee')),
            active boolean NOT NULL DEFAULT true,
            CHECK (role <> 'owner' OR active)
        )
    """)
    op.execute("CREATE UNIQUE INDEX one_owner ON accounts(role) WHERE role = 'owner'")
    op.execute("""
        CREATE TABLE web_sessions (
            token_hash varchar(64) PRIMARY KEY,
            account_id integer NOT NULL REFERENCES accounts(id),
            expires_at timestamptz NOT NULL
        )
    """)
    op.execute("CREATE INDEX ix_web_sessions_account_id ON web_sessions(account_id)")
    op.execute("""
        CREATE TABLE audit_log (
            id serial PRIMARY KEY,
            created_at timestamptz NOT NULL DEFAULT now(),
            actor_id integer NOT NULL REFERENCES accounts(id),
            role varchar(12) NOT NULL,
            action text NOT NULL,
            object_type text NOT NULL,
            object_id integer NOT NULL
        )
    """)


def downgrade():
    op.drop_table("audit_log")
    op.drop_table("web_sessions")
    op.drop_table("accounts")
