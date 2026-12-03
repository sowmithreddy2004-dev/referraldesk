"""inbox attachments, client settings, provider profiles

Revision ID: 0004
Revises: 0003
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = '0004'
down_revision: Union[str, Sequence[str], None] = '0003'
branch_labels = None
depends_on = None


def upgrade() -> None:
    # The app also creates these tables on startup (checkfirst), so be idempotent.
    existing = sa.inspect(op.get_bind()).get_table_names()
    if 'inbox_attachments' not in existing:
        op.create_table(
            'inbox_attachments',
            sa.Column('id', sa.String(), primary_key=True),
            sa.Column('inbox_message_id', sa.String(), sa.ForeignKey('inbox_messages.id'), nullable=False, index=True),
            sa.Column('file_name', sa.String(), nullable=False),
            sa.Column('content_type', sa.String(), nullable=True),
            sa.Column('size_bytes', sa.Integer(), nullable=False),
            sa.Column('storage_path', sa.String(), nullable=False),
            sa.Column('text_excerpt', sa.Text(), nullable=True),
            sa.Column('created_at', sa.DateTime(), nullable=True),
        )
    if 'app_settings' not in existing:
        op.create_table(
            'app_settings',
            sa.Column('key', sa.String(), primary_key=True),
            sa.Column('value', sa.Text(), nullable=True),
            sa.Column('updated_at', sa.DateTime(), nullable=True),
        )
    if 'provider_profiles' not in existing:
        op.create_table(
            'provider_profiles',
            sa.Column('provider_id', sa.String(), sa.ForeignKey('providers.id'), primary_key=True),
            sa.Column('npi', sa.String(), nullable=True, index=True),
            sa.Column('credential', sa.String(), nullable=True),
            sa.Column('address', sa.String(), nullable=True),
            sa.Column('phone', sa.String(), nullable=True),
            sa.Column('taxonomy', sa.String(), nullable=True),
            sa.Column('source', sa.String(), nullable=True),
            sa.Column('imported_at', sa.DateTime(), nullable=True),
        )


def downgrade() -> None:
    op.drop_table('provider_profiles')
    op.drop_table('app_settings')
    op.drop_table('inbox_attachments')
