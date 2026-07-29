"""add payment_method to sales

Revision ID: 0eed094cc00b
Revises: 378043ba77c0
Create Date: 2026-02-10 21:02:57.291277

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

# revision identifiers, used by Alembic.
revision: str = "0eed094cc00b"
down_revision: Union[str, None] = "378043ba77c0"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def _has_table(table_name: str) -> bool:
    return sa.inspect(op.get_bind()).has_table(table_name)


def _has_column(table_name: str, column_name: str) -> bool:
    if not _has_table(table_name):
        return False
    return any(
        column["name"] == column_name
        for column in sa.inspect(op.get_bind()).get_columns(table_name)
    )

def upgrade() -> None:
    if not _has_column("sales", "payment_method"):
        op.add_column("sales", sa.Column("payment_method", sa.String(length=20), server_default="cash", nullable=False))

def downgrade() -> None:
    op.drop_column("sales", "payment_method")
