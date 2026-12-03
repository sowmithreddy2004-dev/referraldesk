"""external intake: referral partners and outside submissions

Revision ID: 0003
Revises: 0002
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = '0003'
down_revision: Union[str, Sequence[str], None] = '0002'
branch_labels = None
depends_on = None


def upgrade() -> None:
    # The app also creates these tables on startup (checkfirst), so be idempotent.
    existing = sa.inspect(op.get_bind()).get_table_names()
    if 'referral_partners' not in existing:
        op.create_table(
            'referral_partners',
            sa.Column('id', sa.String(), primary_key=True),
            sa.Column('name', sa.String(), nullable=False),
            sa.Column('contact_email', sa.String(), nullable=True),
            sa.Column('api_key_hash', sa.String(), nullable=False, index=True),
            sa.Column('key_prefix', sa.String(), nullable=False),
            sa.Column('inbound_token', sa.String(), nullable=False, index=True),
            sa.Column('trusted', sa.Boolean(), nullable=False),
            sa.Column('active', sa.Boolean(), nullable=False),
            sa.Column('created_at', sa.DateTime(), nullable=True),
            sa.Column('last_used_at', sa.DateTime(), nullable=True),
            sa.Column('submissions', sa.Integer(), nullable=False),
        )
    if 'external_submissions' not in existing:
        op.create_table(
            'external_submissions',
            sa.Column('id', sa.String(), primary_key=True),
            sa.Column('inbox_message_id', sa.String(), sa.ForeignKey('inbox_messages.id'), nullable=False, index=True),
            sa.Column('channel', sa.String(), nullable=False),
            sa.Column('partner_id', sa.String(), sa.ForeignKey('referral_partners.id'), nullable=True),
            sa.Column('submitter_type', sa.String(), nullable=True),
            sa.Column('submitter_name', sa.String(), nullable=True),
            sa.Column('submitter_org', sa.String(), nullable=True),
            sa.Column('submitter_email', sa.String(), nullable=True),
            sa.Column('submitter_phone', sa.String(), nullable=True),
            sa.Column('created_at', sa.DateTime(), nullable=True),
        )


def downgrade() -> None:
    op.drop_table('external_submissions')
    op.drop_table('referral_partners')
