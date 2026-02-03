"""Create sentiment_index table for Fear & Greed and other daily indices.

Revision ID: 007
Revises: 006
Create Date: 2026-02-01
"""

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "007"
down_revision: Union[str, None] = "006"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "sentiment_index",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("source", sa.String(30), nullable=False),
        sa.Column("date", sa.DateTime(timezone=True), nullable=False),
        sa.Column("value", sa.Float(), nullable=False),
        sa.Column("label", sa.String(20), nullable=True),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("source", "date", name="uq_sentiment_source_date"),
    )
    op.create_index("ix_sentiment_source_date", "sentiment_index", ["source", "date"])


def downgrade() -> None:
    op.drop_index("ix_sentiment_source_date", table_name="sentiment_index")
    op.drop_table("sentiment_index")
