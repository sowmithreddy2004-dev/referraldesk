"""inbox messages (multi-channel intake)

Revision ID: 0002
Revises: 0001
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = '0002'
down_revision: Union[str, Sequence[str], None] = '0001'
branch_labels = None
depends_on = None


def upgrade() -> None:
    # The app also creates this table on startup (checkfirst), so be idempotent.
    if 'inbox_messages' in sa.inspect(op.get_bind()).get_table_names():
        return
    op.create_table(
        'inbox_messages',
        sa.Column('id', sa.String(), nullable=False),
        sa.Column('source', sa.String(), nullable=False),
        sa.Column('sender', sa.String(), nullable=True),
        sa.Column('subject', sa.String(), nullable=True),
        sa.Column('body', sa.Text(), nullable=False),
        sa.Column('received_at', sa.DateTime(), nullable=True),
        sa.Column('status', sa.String(), nullable=False),
        sa.Column('urgency', sa.String(), nullable=True),
        sa.Column('specialty', sa.String(), nullable=True),
        sa.Column('patient_id', sa.String(), nullable=True),
        sa.Column('confidence', sa.Float(), nullable=True),
        sa.Column('extracted', sa.Text(), nullable=True),
        sa.Column('ai_mode', sa.String(), nullable=True),
        sa.Column('referral_id', sa.String(), nullable=True),
        sa.Column('handled_at', sa.DateTime(), nullable=True),
        sa.ForeignKeyConstraint(['patient_id'], ['patients.id']),
        sa.ForeignKeyConstraint(['referral_id'], ['referrals.id']),
        sa.PrimaryKeyConstraint('id'),
    )
    op.create_index('ix_inbox_messages_source', 'inbox_messages', ['source'])
    op.create_index('ix_inbox_messages_received_at', 'inbox_messages', ['received_at'])
    op.create_index('ix_inbox_messages_status', 'inbox_messages', ['status'])


def downgrade() -> None:
    op.drop_table('inbox_messages')
