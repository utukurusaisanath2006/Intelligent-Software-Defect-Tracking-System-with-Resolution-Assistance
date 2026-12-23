"""Add SLA/ML feedback tracking on issues and notification preferences on users

Revision ID: 2f9a7d8c4b11
Revises: 13d0c539819d
Create Date: 2026-12-07 18:45:00.000000

"""
from alembic import op
import sqlalchemy as sa


revision = '2f9a7d8c4b11'
down_revision = '13d0c539819d'
branch_labels = None
depends_on = None


def upgrade():
    with op.batch_alter_table('issues', schema=None) as batch_op:
        batch_op.add_column(sa.Column('predicted_severity', sa.String(length=20), nullable=True))

    with op.batch_alter_table('users', schema=None) as batch_op:
        batch_op.add_column(sa.Column('notify_assigned', sa.Boolean(), nullable=False, server_default=sa.true()))
        batch_op.add_column(sa.Column('notify_status', sa.Boolean(), nullable=False, server_default=sa.true()))
        batch_op.add_column(sa.Column('notify_comment', sa.Boolean(), nullable=False, server_default=sa.true()))
        batch_op.add_column(sa.Column('notify_transfer', sa.Boolean(), nullable=False, server_default=sa.true()))


def downgrade():
    with op.batch_alter_table('users', schema=None) as batch_op:
        batch_op.drop_column('notify_transfer')
        batch_op.drop_column('notify_comment')
        batch_op.drop_column('notify_status')
        batch_op.drop_column('notify_assigned')

    with op.batch_alter_table('issues', schema=None) as batch_op:
        batch_op.drop_column('predicted_severity')
