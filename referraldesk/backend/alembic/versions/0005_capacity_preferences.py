"""provider capacity and patient preferences

Revision ID: 0005
Revises: 0004
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = '0005'
down_revision: Union[str, Sequence[str], None] = '0004'
branch_labels = None
depends_on = None


def upgrade() -> None:
    # The app also creates these tables on startup (checkfirst), so be idempotent.
    existing = sa.inspect(op.get_bind()).get_table_names()
    if 'provider_capacity' not in existing:
        op.create_table(
            'provider_capacity',
            sa.Column('provider_id', sa.String(), sa.ForeignKey('providers.id'), primary_key=True),
            sa.Column('wait_days', sa.Integer(), nullable=True),
            sa.Column('accepts_new', sa.Boolean(), nullable=False),
            sa.Column('languages', sa.String(), nullable=True),
            sa.Column('gender', sa.String(), nullable=True),
            sa.Column('telehealth', sa.Boolean(), nullable=False),
            sa.Column('updated_at', sa.DateTime(), nullable=True),
        )
    if 'patient_preferences' not in existing:
        op.create_table(
            'patient_preferences',
            sa.Column('patient_id', sa.String(), sa.ForeignKey('patients.id'), primary_key=True),
            sa.Column('language', sa.String(), nullable=True),
            sa.Column('provider_gender', sa.String(), nullable=True),
            sa.Column('max_distance_km', sa.Integer(), nullable=True),
            sa.Column('telehealth_ok', sa.Boolean(), nullable=False),
            sa.Column('notes', sa.String(), nullable=True),
            sa.Column('updated_at', sa.DateTime(), nullable=True),
        )


def downgrade() -> None:
    op.drop_table('patient_preferences')
    op.drop_table('provider_capacity')
