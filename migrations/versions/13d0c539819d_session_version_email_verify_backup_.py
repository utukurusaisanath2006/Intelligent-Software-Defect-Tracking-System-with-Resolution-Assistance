"""session version email verify backup codes and audit triggers

Revision ID: 13d0c539819d
Revises: 0b13a3c973cb
Create Date: 2026-12-04 14:17:17.214198

"""
from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision = '13d0c539819d'
down_revision = '0b13a3c973cb'
branch_labels = None
depends_on = None


def upgrade():
    with op.batch_alter_table('users', schema=None) as batch_op:
        batch_op.add_column(sa.Column('email_verified', sa.Boolean(), nullable=False, server_default=sa.true()))
        batch_op.add_column(sa.Column('session_version', sa.Integer(), nullable=False, server_default='1'))
        batch_op.add_column(sa.Column('totp_backup_codes', sa.Text(), nullable=True))

    bind = op.get_bind()
    dialect = bind.dialect.name
    if dialect == 'sqlite':
        op.execute(
            "CREATE TRIGGER IF NOT EXISTS trg_activities_no_update "
            "BEFORE UPDATE ON activities "
            "BEGIN SELECT RAISE(ABORT, 'Audit log entries are append-only and cannot be modified.'); END;"
        )
        op.execute(
            "CREATE TRIGGER IF NOT EXISTS trg_activities_no_delete "
            "BEFORE DELETE ON activities "
            "BEGIN SELECT RAISE(ABORT, 'Audit log entries are append-only and cannot be deleted.'); END;"
        )
    elif dialect == 'postgresql':
        op.execute(
            "CREATE OR REPLACE FUNCTION prevent_activity_mutation() RETURNS trigger AS $$ "
            "BEGIN RAISE EXCEPTION 'Audit log entries are append-only and cannot be modified or deleted.'; END; "
            "$$ LANGUAGE plpgsql;"
        )
        op.execute("DROP TRIGGER IF EXISTS trg_activities_no_update ON activities;")
        op.execute(
            "CREATE TRIGGER trg_activities_no_update BEFORE UPDATE ON activities "
            "FOR EACH ROW EXECUTE FUNCTION prevent_activity_mutation();"
        )
        op.execute("DROP TRIGGER IF EXISTS trg_activities_no_delete ON activities;")
        op.execute(
            "CREATE TRIGGER trg_activities_no_delete BEFORE DELETE ON activities "
            "FOR EACH ROW EXECUTE FUNCTION prevent_activity_mutation();"
        )


def downgrade():
    bind = op.get_bind()
    dialect = bind.dialect.name
    if dialect == 'sqlite':
        op.execute("DROP TRIGGER IF EXISTS trg_activities_no_delete;")
        op.execute("DROP TRIGGER IF EXISTS trg_activities_no_update;")
    elif dialect == 'postgresql':
        op.execute("DROP TRIGGER IF EXISTS trg_activities_no_delete ON activities;")
        op.execute("DROP TRIGGER IF EXISTS trg_activities_no_update ON activities;")
        op.execute("DROP FUNCTION IF EXISTS prevent_activity_mutation();")

    with op.batch_alter_table('users', schema=None) as batch_op:
        batch_op.drop_column('totp_backup_codes')
        batch_op.drop_column('session_version')
        batch_op.drop_column('email_verified')
