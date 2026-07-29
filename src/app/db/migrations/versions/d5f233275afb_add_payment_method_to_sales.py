"""recovered no-op for payment method

Revision ID: d5f233275afb
Revises: c0ffee000001
Create Date: 2026-02-10

This source file was recovered as an empty stub. The payment_method schema
change is represented by revision 0eed094cc00b, so this revision only
preserves Alembic history.
"""

from typing import Sequence, Union


# revision identifiers, used by Alembic.
revision: str = "d5f233275afb"
down_revision: Union[str, None] = "c0ffee000001"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    pass


def downgrade() -> None:
    pass
