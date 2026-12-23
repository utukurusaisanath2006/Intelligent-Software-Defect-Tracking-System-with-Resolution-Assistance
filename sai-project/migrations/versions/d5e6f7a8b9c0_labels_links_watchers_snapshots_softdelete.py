"""Add labels, issue links, watchers, sprint snapshots and soft delete.

Revision ID: d5e6f7a8b9c0
Revises: 4a8b2c9d1e03
Create Date: 2026-12-10 12:00:00.000000
"""

from alembic import op
import sqlalchemy as sa


revision = 'd5e6f7a8b9c0'
down_revision = '4a8b2c9d1e03'
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        'labels',
        sa.Column('id', sa.Integer(), nullable=False),
        sa.Column('project_id', sa.Integer(), nullable=False),
        sa.Column('name', sa.String(length=50), nullable=False),
        sa.Column('color', sa.String(length=7), nullable=False),
        sa.Column('created_at', sa.DateTime(), nullable=False),
        sa.ForeignKeyConstraint(['project_id'], ['projects.id']),
        sa.PrimaryKeyConstraint('id'),
        sa.UniqueConstraint('project_id', 'name', name='uq_label_project_name'),
    )
    op.create_index('ix_labels_project_id', 'labels', ['project_id'])
    op.create_table(
        'issue_labels',
        sa.Column('issue_id', sa.Integer(), nullable=False),
        sa.Column('label_id', sa.Integer(), nullable=False),
        sa.ForeignKeyConstraint(['issue_id'], ['issues.id']),
        sa.ForeignKeyConstraint(['label_id'], ['labels.id']),
        sa.PrimaryKeyConstraint('issue_id', 'label_id'),
    )
    op.create_table(
        'issue_links',
        sa.Column('id', sa.Integer(), nullable=False),
        sa.Column('issue_id', sa.Integer(), nullable=False),
        sa.Column('linked_issue_id', sa.Integer(), nullable=False),
        sa.Column('link_type', sa.String(length=20), nullable=False),
        sa.Column('created_by_id', sa.Integer(), nullable=True),
        sa.Column('created_at', sa.DateTime(), nullable=False),
        sa.CheckConstraint('issue_id != linked_issue_id', name='ck_issue_link_not_self'),
        sa.CheckConstraint(
            "link_type IN ('duplicate', 'blocks', 'related')",
            name='ck_issue_link_type',
        ),
        sa.ForeignKeyConstraint(['issue_id'], ['issues.id']),
        sa.ForeignKeyConstraint(['linked_issue_id'], ['issues.id']),
        sa.ForeignKeyConstraint(['created_by_id'], ['users.id']),
        sa.PrimaryKeyConstraint('id'),
        sa.UniqueConstraint('issue_id', 'linked_issue_id', 'link_type', name='uq_issue_link'),
    )
    op.create_index('ix_issue_links_issue_id', 'issue_links', ['issue_id'])
    op.create_index('ix_issue_links_linked_issue_id', 'issue_links', ['linked_issue_id'])
    op.create_table(
        'issue_watchers',
        sa.Column('id', sa.Integer(), nullable=False),
        sa.Column('issue_id', sa.Integer(), nullable=False),
        sa.Column('user_id', sa.Integer(), nullable=False),
        sa.Column('created_at', sa.DateTime(), nullable=False),
        sa.ForeignKeyConstraint(['issue_id'], ['issues.id']),
        sa.ForeignKeyConstraint(['user_id'], ['users.id']),
        sa.PrimaryKeyConstraint('id'),
        sa.UniqueConstraint('issue_id', 'user_id', name='uq_issue_watcher'),
    )
    op.create_index('ix_issue_watchers_issue_id', 'issue_watchers', ['issue_id'])
    op.create_index('ix_issue_watchers_user_id', 'issue_watchers', ['user_id'])
    op.create_table(
        'sprint_snapshots',
        sa.Column('id', sa.Integer(), nullable=False),
        sa.Column('sprint_id', sa.Integer(), nullable=False),
        sa.Column('snapshot_date', sa.Date(), nullable=False),
        sa.Column('total_issues', sa.Integer(), nullable=False),
        sa.Column('open_issues', sa.Integer(), nullable=False),
        sa.Column('done_issues', sa.Integer(), nullable=False),
        sa.Column('created_at', sa.DateTime(), nullable=False),
        sa.ForeignKeyConstraint(['sprint_id'], ['sprints.id']),
        sa.PrimaryKeyConstraint('id'),
        sa.UniqueConstraint('sprint_id', 'snapshot_date', name='uq_sprint_snapshot_day'),
    )
    op.create_index('ix_sprint_snapshots_sprint_id', 'sprint_snapshots', ['sprint_id'])
    with op.batch_alter_table('issues') as batch_op:
        batch_op.add_column(sa.Column('deleted_at', sa.DateTime(), nullable=True))
        batch_op.create_index('ix_issues_deleted_at', ['deleted_at'], unique=False)


def downgrade():
    with op.batch_alter_table('issues') as batch_op:
        batch_op.drop_index('ix_issues_deleted_at')
        batch_op.drop_column('deleted_at')

    op.drop_index('ix_sprint_snapshots_sprint_id', table_name='sprint_snapshots')
    op.drop_table('sprint_snapshots')
    op.drop_index('ix_issue_watchers_user_id', table_name='issue_watchers')
    op.drop_index('ix_issue_watchers_issue_id', table_name='issue_watchers')
    op.drop_table('issue_watchers')
    op.drop_index('ix_issue_links_linked_issue_id', table_name='issue_links')
    op.drop_index('ix_issue_links_issue_id', table_name='issue_links')
    op.drop_table('issue_links')
    op.drop_table('issue_labels')
    op.drop_index('ix_labels_project_id', table_name='labels')
    op.drop_table('labels')
