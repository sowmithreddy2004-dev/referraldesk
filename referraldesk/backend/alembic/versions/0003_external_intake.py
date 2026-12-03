"""external intake, sign-in and assistant actions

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
            sa.Column('patient_first_name', sa.String(), nullable=True),
            sa.Column('patient_last_name', sa.String(), nullable=True),
            sa.Column('patient_dob', sa.String(), nullable=True),
            sa.Column('created_at', sa.DateTime(), nullable=True),
        )


    if 'users' not in existing:
        op.create_table(
            'users',
            sa.Column('id', sa.String(), primary_key=True),
            sa.Column('email', sa.String(), nullable=False, unique=True, index=True),
            sa.Column('name', sa.String(), nullable=False),
            sa.Column('password_hash', sa.String(), nullable=False),
            sa.Column('role', sa.String(), nullable=False),
            sa.Column('active', sa.Boolean(), nullable=False),
            sa.Column('created_at', sa.DateTime(), nullable=True),
            sa.Column('last_login_at', sa.DateTime(), nullable=True),
        )
    if 'user_sessions' not in existing:
        op.create_table(
            'user_sessions',
            sa.Column('id', sa.String(), primary_key=True),
            sa.Column('token_hash', sa.String(), nullable=False, unique=True, index=True),
            sa.Column('user_id', sa.String(), sa.ForeignKey('users.id'), nullable=False, index=True),
            sa.Column('created_at', sa.DateTime(), nullable=True),
            sa.Column('expires_at', sa.DateTime(), nullable=False),
        )
    if 'chat_actions' not in existing:
        op.create_table(
            'chat_actions',
            sa.Column('id', sa.String(), primary_key=True),
            sa.Column('kind', sa.String(), nullable=False),
            sa.Column('params', sa.Text(), nullable=False),
            sa.Column('summary', sa.String(), nullable=False),
            sa.Column('status', sa.String(), nullable=False),
            sa.Column('result', sa.Text(), nullable=True),
            sa.Column('created_by', sa.String(), sa.ForeignKey('users.id'), nullable=True),
            sa.Column('created_at', sa.DateTime(), nullable=True),
            sa.Column('handled_at', sa.DateTime(), nullable=True),
        )


def downgrade() -> None:
    op.drop_table('chat_actions')
    op.drop_table('user_sessions')
    op.drop_table('users')
    op.drop_table('external_submissions')
    op.drop_table('referral_partners')
