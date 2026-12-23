"""Add composite indexes on issues for analytics and workload queries

Revision ID: 4a8b2c9d1e03
Revises: 2f9a7d8c4b11
Create Date: 2026-12-08 19:25:00.000000

"""
from alembic import op


revision = '4a8b2c9d1e03'
down_revision = '2f9a7d8c4b11'
branch_labels = None
depends_on = None


def upgrade():
    op.create_index('ix_issues_project_status_priority', 'issues', ['project_id', 'status', 'priority'], unique=False)
    op.create_index('ix_issues_assignee_status', 'issues', ['assignee_id', 'status'], unique=False)


def downgrade():
    op.drop_index('ix_issues_assignee_status', table_name='issues')
    op.drop_index('ix_issues_project_status_priority', table_name='issues')
