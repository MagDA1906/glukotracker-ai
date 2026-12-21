"""make measurement moment unique within a dataset

Fails if a dataset already has several measurements for one moment. Rows are
never deleted or changed: duplicates must be resolved before upgrading.

Revision ID: 3f8c1d5a7b92
Revises: 65a91eb8511a
Create Date: 2026-12-21 15:00:00.000000

"""
from collections.abc import Sequence

from alembic import op

# revision identifiers, used by Alembic.
revision: str = '3f8c1d5a7b92'
down_revision: str | Sequence[str] | None = '65a91eb8511a'
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Upgrade schema."""
    op.create_unique_constraint(
        'uq_glucose_measurements_dataset_id_measured_at',
        'glucose_measurements',
        ['dataset_id', 'measured_at'],
    )
    # The constraint's index starts with dataset_id, so this one is redundant.
    op.drop_index(
        op.f('ix_glucose_measurements_dataset_id'),
        table_name='glucose_measurements',
    )


def downgrade() -> None:
    """Downgrade schema."""
    op.create_index(
        op.f('ix_glucose_measurements_dataset_id'),
        'glucose_measurements',
        ['dataset_id'],
        unique=False,
    )
    op.drop_constraint(
        'uq_glucose_measurements_dataset_id_measured_at',
        'glucose_measurements',
        type_='unique',
    )
