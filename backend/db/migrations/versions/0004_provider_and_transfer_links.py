"""Preserve provider transaction IDs and durable transfer-pair links.

Revision ID: 0004_provider_and_transfer_links
Revises: 0003_ledger_safety
"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "0004_provider_and_transfer_links"
down_revision: Union[str, None] = "0003_ledger_safety"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


TRANSACTION_COLUMNS = (
    sa.Column("provider_tx_id", sa.String(length=200), nullable=True),
    sa.Column("transfer_pair_id", sa.String(length=36), nullable=True),
)


def upgrade() -> None:
    inspector = sa.inspect(op.get_bind())
    existing = {column["name"] for column in inspector.get_columns("transactions")}
    for column in TRANSACTION_COLUMNS:
        if column.name not in existing:
            op.add_column("transactions", column)

    indexes = {index["name"] for index in inspector.get_indexes("transactions")}
    for name, column in (
        ("ix_transactions_provider_tx_id", "provider_tx_id"),
        ("ix_transactions_transfer_pair_id", "transfer_pair_id"),
    ):
        if name not in indexes:
            op.create_index(name, "transactions", [column])


def downgrade() -> None:
    raise RuntimeError("Loonatic schema downgrades are not supported; restore a database backup instead.")
