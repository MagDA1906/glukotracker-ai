"""make the dataset owner mandatory

Fails if a dataset has no owner. Rows are never deleted or changed: owners must
be assigned before upgrading, see docs/adr/0002 and the README.

Revision ID: c4a7d09e5b13
Revises: 8b2e6f4c1d90
Create Date: 2026-12-22 19:00:00.000000

"""
from collections.abc import Sequence

import sqlalchemy as sa
from alembic import context, op
from alembic.util import CommandError

# revision identifiers, used by Alembic.
revision: str = 'c4a7d09e5b13'
down_revision: str | Sequence[str] | None = '8b2e6f4c1d90'
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Upgrade schema."""
    # A generated SQL script cannot run this check. NOT NULL still protects it.
    if not context.is_offline_mode():
        ownerless = op.get_bind().scalar(
            sa.text('SELECT count(*) FROM datasets WHERE user_id IS NULL')
        )
        if ownerless:
            raise CommandError(
                f'Datasets without an owner: {ownerless}. Assign owners first, then '
                'upgrade again. See "Upgrading a database with existing Datasets" '
                'in README.md.'
            )

    op.alter_column('datasets', 'user_id', existing_type=sa.Uuid(), nullable=False)


def downgrade() -> None:
    """Downgrade schema."""
    op.alter_column('datasets', 'user_id', existing_type=sa.Uuid(), nullable=True)
