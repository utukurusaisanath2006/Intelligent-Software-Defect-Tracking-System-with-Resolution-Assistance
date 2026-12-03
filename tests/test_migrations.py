"""Database migration integration and schema integrity tests."""

import os
import sqlite3
import pytest
from alembic import command
from alembic.config import Config
from app import create_app
from extensions import db
from models.user import User
from models.project import Project, ProjectMembership
from models.issue import Issue
from tests.conftest import TEST_PASSWORD_HASH


@pytest.fixture(scope='function')
def temp_db_path(tmp_path):
    """Path to an isolated temporary SQLite database for migration testing."""
    return str(tmp_path / 'temp_migration_test.db')


def test_migration_upgrade_and_downgrade_lifecycle(temp_db_path, monkeypatch):
    """Test full upgrade and downgrade cycle on a fresh database using Alembic."""
    uri = f"sqlite:///{temp_db_path.replace(os.sep, '/')}"
    monkeypatch.setenv('DATABASE_URL', uri)
    test_app = create_app('development')

    with test_app.app_context():
        # Configure alembic to point to the migrations directory
        alembic_cfg = Config(os.path.join(test_app.root_path, 'migrations', 'alembic.ini'))
        alembic_cfg.set_main_option('script_location', os.path.join(test_app.root_path, 'migrations'))
        alembic_cfg.set_main_option('sqlalchemy.url', uri)

        # 1. Run upgrade to head
        command.upgrade(alembic_cfg, 'head')

        # Verify all 10 application tables plus alembic_version exist
        conn = sqlite3.connect(temp_db_path)
        cursor = conn.cursor()
        cursor.execute("SELECT name FROM sqlite_master WHERE type='table' ORDER BY name;")
        created_tables = set(r[0] for r in cursor.fetchall())
        conn.close()

        expected_tables = {
            'activities', 'attachments', 'comments', 'issues', 'notifications',
            'project_memberships', 'projects', 'releases', 'sprints', 'users',
            'alembic_version'
        }
        assert expected_tables.issubset(created_tables), f"Missing tables: {expected_tables - created_tables}"

        # 2. Insert records into the freshly migrated schema to ensure constraints and FKs function
        user = User(username='mig_user', email='mig@test.dev', password_hash=TEST_PASSWORD_HASH, first_name='Mig', last_name='Test', role=User.ROLE_ADMIN)
        proj = Project(name='Mig Project', key='MIG', description='Testing migrations', status=Project.STATUS_ACTIVE)
        db.session.add_all([user, proj])
        db.session.flush()

        issue = Issue(
            issue_key='MIG-1',
            title='Test Migrated Issue',
            issue_type=Issue.TYPE_BUG,
            severity=Issue.SEV_MAJOR,
            priority=Issue.PRI_HIGH,
            status=Issue.STATUS_REPORTED,
            project_id=proj.id,
            reporter_id=user.id
        )
        db.session.add(issue)
        db.session.commit()

        # Verify query works on migrated DB
        assert User.query.filter_by(username='mig_user').first() is not None
        assert Issue.query.filter_by(issue_key='MIG-1').first() is not None

        # Clean session
        db.session.remove()

        # 3. Test downgrade to base
        command.downgrade(alembic_cfg, 'base')

        conn = sqlite3.connect(temp_db_path)
        cursor = conn.cursor()
        cursor.execute("SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%';")
        remaining_tables = [r[0] for r in cursor.fetchall()]
        conn.close()

        # Only alembic_version table should remain after downgrade to base
        assert 'users' not in remaining_tables
        assert 'issues' not in remaining_tables
        assert 'projects' not in remaining_tables


def test_existing_database_not_corrupted_or_altered():
    """Ensure the existing development database instance/intellitrack.db has preserved its data."""
    db_path = os.path.join(os.path.dirname(__file__), '..', 'instance', 'intellitrack.db')
    if not os.path.exists(db_path):
        pytest.skip("instance/intellitrack.db does not exist")

    conn = sqlite3.connect(db_path)
    cursor = conn.cursor()
    cursor.execute("SELECT count(*) FROM users;")
    user_count = cursor.fetchone()[0]
    cursor.execute("SELECT count(*) FROM projects;")
    project_count = cursor.fetchone()[0]
    cursor.execute("SELECT count(*) FROM issues;")
    issue_count = cursor.fetchone()[0]
    cursor.execute("SELECT count(*) FROM activities;")
    activity_count = cursor.fetchone()[0]
    conn.close()

    # flask seed-db changes the user list (it merges the shipped demo accounts into the
    # six team accounts) and people add issues locally, so check that the shipped data
    # is still there rather than exact counts.
    assert user_count >= 5, f"Expected at least 5 users, found {user_count}"
    assert project_count == 3, f"Expected 3 projects, found {project_count}"
    assert issue_count >= 13, f"Expected at least 13 issues, found {issue_count}"
    assert activity_count >= 37, f"Expected at least 37 activities, found {activity_count}"


def test_init_db_adds_columns_missing_from_an_older_database(tmp_path, monkeypatch):
    """An older database (like the shipped one) gets new columns from init-db, not an error."""
    db_file = tmp_path / 'old.db'
    conn = sqlite3.connect(str(db_file))
    conn.execute('CREATE TABLE users (id INTEGER PRIMARY KEY)')
    conn.execute('CREATE TABLE issues (id INTEGER PRIMARY KEY)')
    conn.execute('CREATE TABLE transfer_requests (id INTEGER PRIMARY KEY, issue_id INTEGER, '
                 'from_user_id INTEGER, to_user_id INTEGER, reason TEXT, status VARCHAR(20), '
                 'response_note TEXT, created_at DATETIME, decided_at DATETIME)')
    conn.execute("INSERT INTO transfer_requests (id, status) VALUES (1, 'pending')")
    conn.commit()
    conn.close()

    monkeypatch.setenv('DATABASE_URL', f"sqlite:///{str(db_file).replace(os.sep, '/')}")
    app = create_app('development')
    result = app.test_cli_runner().invoke(args=['init-db'])
    assert 'Added missing column transfer_requests.kind' in result.output

    conn = sqlite3.connect(str(db_file))
    assert conn.execute('SELECT kind FROM transfer_requests WHERE id = 1').fetchone()[0] == 'offer'
    conn.close()
