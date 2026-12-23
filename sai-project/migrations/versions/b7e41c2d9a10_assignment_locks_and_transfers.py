"""assignment locks and transfer requests

Revision ID: b7e41c2d9a10
Revises: a5f29a9d3118
Create Date: 2026-12-03 12:00:00.000000

Adds two new tables only; existing tables are not altered.
"""
from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision = 'b7e41c2d9a10'
down_revision = 'a5f29a9d3118'
branch_labels = None
depends_on = None


def upgrade():
    op.create_table('assignment_locks',
    sa.Column('id', sa.Integer(), nullable=False),
    sa.Column('issue_id', sa.Integer(), nullable=False),
    sa.Column('locked_by_id', sa.Integer(), nullable=False),
    sa.Column('reason', sa.Text(), nullable=False),
    sa.Column('created_at', sa.DateTime(), nullable=False),
    sa.ForeignKeyConstraint(['issue_id'], ['issues.id'], ),
    sa.ForeignKeyConstraint(['locked_by_id'], ['users.id'], ),
    sa.PrimaryKeyConstraint('id')
    )
    with op.batch_alter_table('assignment_locks', schema=None) as batch_op:
        batch_op.create_index(batch_op.f('ix_assignment_locks_issue_id'), ['issue_id'], unique=True)

    op.create_table('transfer_requests',
    sa.Column('id', sa.Integer(), nullable=False),
    sa.Column('issue_id', sa.Integer(), nullable=False),
    sa.Column('from_user_id', sa.Integer(), nullable=False),
    sa.Column('to_user_id', sa.Integer(), nullable=False),
    sa.Column('reason', sa.Text(), nullable=False),
    sa.Column('status', sa.String(length=20), nullable=False),
    sa.Column('response_note', sa.Text(), nullable=False),
    sa.Column('created_at', sa.DateTime(), nullable=False),
    sa.Column('decided_at', sa.DateTime(), nullable=True),
    sa.ForeignKeyConstraint(['issue_id'], ['issues.id'], ),
    sa.ForeignKeyConstraint(['from_user_id'], ['users.id'], ),
    sa.ForeignKeyConstraint(['to_user_id'], ['users.id'], ),
    sa.PrimaryKeyConstraint('id')
    )
    with op.batch_alter_table('transfer_requests', schema=None) as batch_op:
        batch_op.create_index(batch_op.f('ix_transfer_requests_issue_id'), ['issue_id'], unique=False)
        batch_op.create_index(batch_op.f('ix_transfer_requests_to_user_id'), ['to_user_id'], unique=False)
        batch_op.create_index(batch_op.f('ix_transfer_requests_status'), ['status'], unique=False)


def downgrade():
    with op.batch_alter_table('transfer_requests', schema=None) as batch_op:
        batch_op.drop_index(batch_op.f('ix_transfer_requests_status'))
        batch_op.drop_index(batch_op.f('ix_transfer_requests_to_user_id'))
        batch_op.drop_index(batch_op.f('ix_transfer_requests_issue_id'))
    op.drop_table('transfer_requests')

    with op.batch_alter_table('assignment_locks', schema=None) as batch_op:
        batch_op.drop_index(batch_op.f('ix_assignment_locks_issue_id'))
    op.drop_table('assignment_locks')
