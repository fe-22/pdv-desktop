"""recovered no-op for initial schema

Revision ID: c0ffee000001
Revises: 2b3c4d5e6f70
Create Date: 2026-02-10

This source file was recovered as an empty stub. It is kept as a no-op
revision so Alembic can preserve the historical chain without guessing DDL.
"""

from typing import Sequence, Union


# revision identifiers, used by Alembic.
revision: str = "c0ffee000001"
down_revision: Union[str, None] = "2b3c4d5e6f70"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    pass


def downgrade() -> None:
    pass
