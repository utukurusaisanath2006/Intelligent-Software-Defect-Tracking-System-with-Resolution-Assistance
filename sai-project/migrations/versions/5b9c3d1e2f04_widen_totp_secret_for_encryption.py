"""Widen users.totp_secret to hold Fernet-encrypted values

Revision ID: 5b9c3d1e2f04
Revises: 4a8b2c9d1e03
Create Date: 2026-12-23 19:30:00.000000

"""
from alembic import op
import sqlalchemy as sa


revision = '5b9c3d1e2f04'
down_revision = '4a8b2c9d1e03'
branch_labels = None
depends_on = None


def upgrade():
    with op.batch_alter_table('users', schema=None) as batch_op:
        batch_op.alter_column(
            'totp_secret',
            existing_type=sa.String(length=64),
            type_=sa.String(length=256),
            existing_nullable=True,
        )


def downgrade():
    with op.batch_alter_table('users', schema=None) as batch_op:
        batch_op.alter_column(
            'totp_secret',
            existing_type=sa.String(length=256),
            type_=sa.String(length=64),
            existing_nullable=True,
        )
