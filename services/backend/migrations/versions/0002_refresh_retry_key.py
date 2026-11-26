"""remember the retry key of a token renewal

A renewal whose answer is lost on the way is repeated by the client with the
same, by then replaced, refresh token. The server recognises the repeat by a
key the client sent the first time, and keeps that key's hash here.

Revision ID: 0002
Revises: 0001
Create Date: 2026-11-26 23:40:00
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision: str = '0002'
down_revision: str | None = '0001'
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table('refresh_tokens', schema=None) as batch_op:
        batch_op.add_column(sa.Column('rotation_key_hash', sa.String(length=64), nullable=True))


def downgrade() -> None:
    with op.batch_alter_table('refresh_tokens', schema=None) as batch_op:
        batch_op.drop_column('rotation_key_hash')
