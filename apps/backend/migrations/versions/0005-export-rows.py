"""Число клиентских карточек в выгрузке."""

import sqlalchemy as sa
from alembic import op

revision = "0005"
down_revision = "0004"


def upgrade():
    op.add_column("audit_log", sa.Column("export_rows", sa.Integer()))


def downgrade():
    op.drop_column("audit_log", "export_rows")
