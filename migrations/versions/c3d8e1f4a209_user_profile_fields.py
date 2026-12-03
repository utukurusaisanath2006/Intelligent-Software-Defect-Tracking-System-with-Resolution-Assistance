"""Add user profile fields

Revision ID: c3d8e1f4a209
Revises: b7e41c2d9a10
Create Date: 2026-12-03 19:25:00.000000

"""
from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision = 'c3d8e1f4a209'
down_revision = 'b7e41c2d9a10'
branch_labels = None
depends_on = None


def upgrade():
    with op.batch_alter_table('users', schema=None) as batch_op:
        batch_op.add_column(sa.Column('gender', sa.String(length=30), nullable=False, server_default=''))
        batch_op.add_column(sa.Column('phone', sa.String(length=30), nullable=False, server_default=''))
        batch_op.add_column(sa.Column('job_title', sa.String(length=100), nullable=False, server_default=''))
        batch_op.add_column(sa.Column('department', sa.String(length=100), nullable=False, server_default=''))
        batch_op.add_column(sa.Column('location', sa.String(length=100), nullable=False, server_default=''))
        batch_op.add_column(sa.Column('bio', sa.Text(), nullable=False, server_default=''))


def downgrade():
    with op.batch_alter_table('users', schema=None) as batch_op:
        batch_op.drop_column('bio')
        batch_op.drop_column('location')
        batch_op.drop_column('department')
        batch_op.drop_column('job_title')
        batch_op.drop_column('phone')
        batch_op.drop_column('gender')
