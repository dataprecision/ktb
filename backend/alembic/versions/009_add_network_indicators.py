"""Add 9 network activity indicator columns to cycle_indicators.

active_addr_mom, addr_bal_growth, hash_ribbon, fee_multiple,
tx_momentum, roi_1yr, roi_30d, vol_momentum, nvm_ratio.

Revision ID: 009
Revises: 008
Create Date: 2026-02-02
"""

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "009"
down_revision: Union[str, None] = "008"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

_NEW_COLUMNS = [
    "active_addr_mom",
    "addr_bal_growth",
    "hash_ribbon",
    "fee_multiple",
    "tx_momentum",
    "roi_1yr",
    "roi_30d",
    "vol_momentum",
    "nvm_ratio",
]


def upgrade() -> None:
    for col in _NEW_COLUMNS:
        op.add_column("cycle_indicators", sa.Column(col, sa.Float(), nullable=True))


def downgrade() -> None:
    for col in reversed(_NEW_COLUMNS):
        op.drop_column("cycle_indicators", col)
