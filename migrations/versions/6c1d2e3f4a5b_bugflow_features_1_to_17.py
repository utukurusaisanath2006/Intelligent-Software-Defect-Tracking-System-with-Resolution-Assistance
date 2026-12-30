"""Add labels, saved filters, recently viewed, outgoing webhooks, and issue/comment enhancements

Revision ID: 6c1d2e3f4a5b
Revises: 48a4e93d61a8
Create Date: 2026-12-30 19:05:00.000000

"""
from alembic import op
import sqlalchemy as sa


revision = '6c1d2e3f4a5b'
down_revision = '48a4e93d61a8'
branch_labels = None
depends_on = None


def upgrade():
    # Issue structured environment, archive, duplicate merge, and deadline columns
    with op.batch_alter_table('issues', schema=None) as batch_op:
        batch_op.add_column(sa.Column('browser', sa.String(length=100), nullable=False, server_default=''))
        batch_op.add_column(sa.Column('os_info', sa.String(length=100), nullable=False, server_default=''))
        batch_op.add_column(sa.Column('app_version', sa.String(length=60), nullable=False, server_default=''))
        batch_op.add_column(sa.Column('is_archived', sa.Boolean(), nullable=False, server_default=sa.false()))
        batch_op.add_column(sa.Column('archived_at', sa.DateTime(), nullable=True))
        batch_op.add_column(sa.Column('merged_into_id', sa.Integer(), nullable=True))
        batch_op.add_column(sa.Column('due_date', sa.Date(), nullable=True))
        batch_op.add_column(sa.Column('deadline_alert_sent_at', sa.DateTime(), nullable=True))
        batch_op.create_index('ix_issues_is_archived', ['is_archived'], unique=False)
        batch_op.create_index('ix_issues_merged_into_id', ['merged_into_id'], unique=False)
        batch_op.create_index('ix_issues_due_date', ['due_date'], unique=False)
        batch_op.create_foreign_key('fk_issues_merged_into_id', 'issues', ['merged_into_id'], ['id'])

    # Comment threading, editing, and soft deletion columns
    with op.batch_alter_table('comments', schema=None) as batch_op:
        batch_op.add_column(sa.Column('parent_id', sa.Integer(), nullable=True))
        batch_op.add_column(sa.Column('edited_at', sa.DateTime(), nullable=True))
        batch_op.add_column(sa.Column('is_deleted', sa.Boolean(), nullable=False, server_default=sa.false()))
        batch_op.create_index('ix_comments_parent_id', ['parent_id'], unique=False)
        batch_op.create_foreign_key('fk_comments_parent_id', 'comments', ['parent_id'], ['id'])

    # Labels and issue_labels join table
    op.create_table(
        'labels',
        sa.Column('id', sa.Integer(), nullable=False),
        sa.Column('name', sa.String(length=40), nullable=False),
        sa.Column('color', sa.String(length=20), nullable=False),
        sa.Column('project_id', sa.Integer(), nullable=True),
        sa.Column('created_at', sa.DateTime(), nullable=False),
        sa.ForeignKeyConstraint(['project_id'], ['projects.id']),
        sa.PrimaryKeyConstraint('id'),
        sa.UniqueConstraint('name', 'project_id', name='uq_label_name_project'),
    )
    op.create_index('ix_labels_project_id', 'labels', ['project_id'], unique=False)

    op.create_table(
        'issue_labels',
        sa.Column('issue_id', sa.Integer(), nullable=False),
        sa.Column('label_id', sa.Integer(), nullable=False),
        sa.ForeignKeyConstraint(['issue_id'], ['issues.id'], ondelete='CASCADE'),
        sa.ForeignKeyConstraint(['label_id'], ['labels.id'], ondelete='CASCADE'),
        sa.PrimaryKeyConstraint('issue_id', 'label_id'),
    )

    # Saved search filters
    op.create_table(
        'saved_filters',
        sa.Column('id', sa.Integer(), nullable=False),
        sa.Column('user_id', sa.Integer(), nullable=False),
        sa.Column('name', sa.String(length=80), nullable=False),
        sa.Column('query_string', sa.String(length=500), nullable=False),
        sa.Column('created_at', sa.DateTime(), nullable=False),
        sa.ForeignKeyConstraint(['user_id'], ['users.id'], ondelete='CASCADE'),
        sa.PrimaryKeyConstraint('id'),
    )
    op.create_index('ix_saved_filters_user_id', 'saved_filters', ['user_id'], unique=False)

    # Recently viewed issues
    op.create_table(
        'recently_viewed_issues',
        sa.Column('id', sa.Integer(), nullable=False),
        sa.Column('user_id', sa.Integer(), nullable=False),
        sa.Column('issue_id', sa.Integer(), nullable=False),
        sa.Column('viewed_at', sa.DateTime(), nullable=False),
        sa.ForeignKeyConstraint(['issue_id'], ['issues.id'], ondelete='CASCADE'),
        sa.ForeignKeyConstraint(['user_id'], ['users.id'], ondelete='CASCADE'),
        sa.PrimaryKeyConstraint('id'),
        sa.UniqueConstraint('user_id', 'issue_id', name='uq_recently_viewed_user_issue'),
    )
    op.create_index('ix_recently_viewed_issues_user_id', 'recently_viewed_issues', ['user_id'], unique=False)
    op.create_index('ix_recently_viewed_issues_issue_id', 'recently_viewed_issues', ['issue_id'], unique=False)
    op.create_index('ix_recently_viewed_issues_viewed_at', 'recently_viewed_issues', ['viewed_at'], unique=False)

    # Outgoing webhooks & delivery logs
    op.create_table(
        'outgoing_webhooks',
        sa.Column('id', sa.Integer(), nullable=False),
        sa.Column('name', sa.String(length=100), nullable=False),
        sa.Column('target_url', sa.String(length=500), nullable=False),
        sa.Column('secret', sa.String(length=128), nullable=False),
        sa.Column('events', sa.String(length=300), nullable=False),
        sa.Column('is_active', sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.Column('created_by', sa.Integer(), nullable=True),
        sa.Column('created_at', sa.DateTime(), nullable=False),
        sa.Column('updated_at', sa.DateTime(), nullable=True),
        sa.ForeignKeyConstraint(['created_by'], ['users.id']),
        sa.PrimaryKeyConstraint('id'),
    )

    op.create_table(
        'webhook_deliveries',
        sa.Column('id', sa.Integer(), nullable=False),
        sa.Column('webhook_id', sa.Integer(), nullable=False),
        sa.Column('event_type', sa.String(length=50), nullable=False),
        sa.Column('status_code', sa.Integer(), nullable=True),
        sa.Column('success', sa.Boolean(), nullable=False),
        sa.Column('response_excerpt', sa.String(length=300), nullable=False),
        sa.Column('error_message', sa.String(length=300), nullable=False),
        sa.Column('duration_ms', sa.Integer(), nullable=False),
        sa.Column('delivered_at', sa.DateTime(), nullable=False),
        sa.ForeignKeyConstraint(['webhook_id'], ['outgoing_webhooks.id'], ondelete='CASCADE'),
        sa.PrimaryKeyConstraint('id'),
    )
    op.create_index('ix_webhook_deliveries_webhook_id', 'webhook_deliveries', ['webhook_id'], unique=False)
    op.create_index('ix_webhook_deliveries_delivered_at', 'webhook_deliveries', ['delivered_at'], unique=False)


def downgrade():
    op.drop_index('ix_webhook_deliveries_delivered_at', table_name='webhook_deliveries')
    op.drop_index('ix_webhook_deliveries_webhook_id', table_name='webhook_deliveries')
    op.drop_table('webhook_deliveries')
    op.drop_table('outgoing_webhooks')

    op.drop_index('ix_recently_viewed_issues_viewed_at', table_name='recently_viewed_issues')
    op.drop_index('ix_recently_viewed_issues_issue_id', table_name='recently_viewed_issues')
    op.drop_index('ix_recently_viewed_issues_user_id', table_name='recently_viewed_issues')
    op.drop_table('recently_viewed_issues')

    op.drop_index('ix_saved_filters_user_id', table_name='saved_filters')
    op.drop_table('saved_filters')

    op.drop_table('issue_labels')
    op.drop_index('ix_labels_project_id', table_name='labels')
    op.drop_table('labels')

    with op.batch_alter_table('comments', schema=None) as batch_op:
        batch_op.drop_constraint('fk_comments_parent_id', type_='foreignkey')
        batch_op.drop_index('ix_comments_parent_id')
        batch_op.drop_column('is_deleted')
        batch_op.drop_column('edited_at')
        batch_op.drop_column('parent_id')

    with op.batch_alter_table('issues', schema=None) as batch_op:
        batch_op.drop_constraint('fk_issues_merged_into_id', type_='foreignkey')
        batch_op.drop_index('ix_issues_due_date')
        batch_op.drop_index('ix_issues_merged_into_id')
        batch_op.drop_index('ix_issues_is_archived')
        batch_op.drop_column('deadline_alert_sent_at')
        batch_op.drop_column('due_date')
        batch_op.drop_column('merged_into_id')
        batch_op.drop_column('archived_at')
        batch_op.drop_column('is_archived')
        batch_op.drop_column('app_version')
        batch_op.drop_column('os_info')
        batch_op.drop_column('browser')
