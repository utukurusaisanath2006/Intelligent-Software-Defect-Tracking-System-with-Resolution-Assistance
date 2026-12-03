"""transfer requests work both ways: offer or claim

Revision ID: c3a8d51f7e22
Revises: b7e41c2d9a10
Create Date: 2026-12-03 14:30:00.000000

Adds ``kind`` to ``transfer_requests``. Existing rows become ``offer``, which is what
they were (the assignee asking someone else to take over).
"""
from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision = 'c3a8d51f7e22'
down_revision = 'b7e41c2d9a10'
branch_labels = None
depends_on = None


def upgrade():
    with op.batch_alter_table('transfer_requests', schema=None) as batch_op:
        batch_op.add_column(sa.Column('kind', sa.String(length=10), nullable=False, server_default='offer'))


def downgrade():
    with op.batch_alter_table('transfer_requests', schema=None) as batch_op:
        batch_op.drop_column('kind')
