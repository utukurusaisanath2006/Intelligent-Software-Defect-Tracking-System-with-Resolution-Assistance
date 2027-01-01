"""Add role permissions, approvals, system config options, issue hierarchy, and backlog order

Revision ID: 7d2e3f4a5b6c
Revises: 6c1d2e3f4a5b
Create Date: 2027-01-01 14:10:00.000000

"""
from alembic import op
import sqlalchemy as sa


revision = '7d2e3f4a5b6c'
down_revision = '6c1d2e3f4a5b'
branch_labels = None
depends_on = None


def upgrade():
    with op.batch_alter_table('issues', schema=None) as batch_op:
        batch_op.add_column(sa.Column('parent_id', sa.Integer(), nullable=True))
        batch_op.add_column(sa.Column('backlog_order', sa.Integer(), nullable=False, server_default='0'))
        batch_op.create_index('ix_issues_parent_id', ['parent_id'], unique=False)
        batch_op.create_index('ix_issues_backlog_order', ['backlog_order'], unique=False)
        batch_op.create_foreign_key('fk_issues_parent_id', 'issues', ['parent_id'], ['id'])

    op.create_table(
        'role_permissions',
        sa.Column('id', sa.Integer(), nullable=False),
        sa.Column('role', sa.String(length=30), nullable=False),
        sa.Column('permission', sa.String(length=50), nullable=False),
        sa.Column('allowed', sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column('updated_at', sa.DateTime(), nullable=True),
        sa.PrimaryKeyConstraint('id'),
        sa.UniqueConstraint('role', 'permission', name='uq_role_permission'),
    )
    op.create_index('ix_role_permissions_role', 'role_permissions', ['role'], unique=False)

    op.create_table(
        'approval_requests',
        sa.Column('id', sa.Integer(), nullable=False),
        sa.Column('issue_id', sa.Integer(), nullable=False),
        sa.Column('requested_by', sa.Integer(), nullable=False),
        sa.Column('reviewer_id', sa.Integer(), nullable=True),
        sa.Column('request_type', sa.String(length=30), nullable=False),
        sa.Column('status', sa.String(length=20), nullable=False),
        sa.Column('summary', sa.String(length=300), nullable=False),
        sa.Column('decision_note', sa.Text(), nullable=False),
        sa.Column('created_at', sa.DateTime(), nullable=False),
        sa.Column('decided_at', sa.DateTime(), nullable=True),
        sa.ForeignKeyConstraint(['issue_id'], ['issues.id'], ondelete='CASCADE'),
        sa.ForeignKeyConstraint(['requested_by'], ['users.id']),
        sa.ForeignKeyConstraint(['reviewer_id'], ['users.id']),
        sa.PrimaryKeyConstraint('id'),
    )
    op.create_index('ix_approval_requests_issue_id', 'approval_requests', ['issue_id'], unique=False)
    op.create_index('ix_approval_requests_status', 'approval_requests', ['status'], unique=False)

    op.create_table(
        'system_config_options',
        sa.Column('id', sa.Integer(), nullable=False),
        sa.Column('option_group', sa.String(length=30), nullable=False),
        sa.Column('key', sa.String(length=40), nullable=False),
        sa.Column('label', sa.String(length=80), nullable=False),
        sa.Column('color', sa.String(length=20), nullable=False),
        sa.Column('sort_order', sa.Integer(), nullable=False, server_default='0'),
        sa.Column('is_active', sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.Column('updated_at', sa.DateTime(), nullable=True),
        sa.PrimaryKeyConstraint('id'),
        sa.UniqueConstraint('option_group', 'key', name='uq_config_group_key'),
    )
    op.create_index('ix_system_config_options_option_group', 'system_config_options', ['option_group'], unique=False)


def downgrade():
    op.drop_index('ix_system_config_options_option_group', table_name='system_config_options')
    op.drop_table('system_config_options')

    op.drop_index('ix_approval_requests_status', table_name='approval_requests')
    op.drop_index('ix_approval_requests_issue_id', table_name='approval_requests')
    op.drop_table('approval_requests')

    op.drop_index('ix_role_permissions_role', table_name='role_permissions')
    op.drop_table('role_permissions')

    with op.batch_alter_table('issues', schema=None) as batch_op:
        batch_op.drop_constraint('fk_issues_parent_id', type_='foreignkey')
        batch_op.drop_index('ix_issues_backlog_order')
        batch_op.drop_index('ix_issues_parent_id')
        batch_op.drop_column('backlog_order')
        batch_op.drop_column('parent_id')
