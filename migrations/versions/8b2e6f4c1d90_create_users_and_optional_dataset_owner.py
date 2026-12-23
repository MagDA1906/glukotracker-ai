"""create users and add an optional dataset owner

Existing datasets are kept without an owner. Owners are assigned by hand before
the next revision makes them mandatory, see docs/adr/0002.

Revision ID: 8b2e6f4c1d90
Revises: 3f8c1d5a7b92
Create Date: 2026-12-22 15:00:00.000000

"""
from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = '8b2e6f4c1d90'
down_revision: str | Sequence[str] | None = '3f8c1d5a7b92'
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Upgrade schema."""
    op.create_table(
        'users',
        sa.Column('id', sa.Uuid(), nullable=False),
        sa.Column('email', sa.String(length=320), nullable=False),
        sa.Column('password_hash', sa.String(length=255), nullable=False),
        sa.Column(
            'created_at',
            sa.DateTime(timezone=True),
            server_default=sa.text('now()'),
            nullable=False,
        ),
        sa.PrimaryKeyConstraint('id'),
        sa.UniqueConstraint('email', name='uq_users_email'),
    )
    op.add_column('datasets', sa.Column('user_id', sa.Uuid(), nullable=True))
    op.create_foreign_key(
        'fk_datasets_user_id_users',
        'datasets',
        'users',
        ['user_id'],
        ['id'],
        ondelete='RESTRICT',
    )
    op.create_index(op.f('ix_datasets_user_id'), 'datasets', ['user_id'], unique=False)


def downgrade() -> None:
    """Downgrade schema. Drops users and ownership; datasets stay."""
    op.drop_index(op.f('ix_datasets_user_id'), table_name='datasets')
    op.drop_constraint('fk_datasets_user_id_users', 'datasets', type_='foreignkey')
    op.drop_column('datasets', 'user_id')
    op.drop_table('users')
