"""Account removal and seeding on a database with the append-only audit triggers.

The other tests build tables with create_all(), which does not add the triggers that
real databases get, so these tests install them first.
"""

import pytest

from app import ensure_audit_triggers
from extensions import db
from models.activity import Activity
from models.assignment import AssignmentLock, TransferRequest
from models.issue import Issue
from models.project import Project, ProjectMembership
from models.user import User
from services.user_service import delete_member_account
from tests.conftest import login


@pytest.fixture
def audited(sample_data):
    ensure_audit_triggers()
    dev = sample_data['dev']
    db.session.add(Activity(actor_id=dev.id, issue_id=sample_data['issue2'].id,
                            event_type=Activity.EVT_USER_UPDATED, details='did some work'))
    db.session.commit()
    return sample_data


def test_member_with_history_can_be_removed(audited):
    dev, admin = audited['dev'], audited['admin']
    dev_id, issue_id = dev.id, audited['issue2'].id
    old_version = dev.session_version

    delete_member_account(dev, actor_user=admin)

    gone = db.session.get(User, dev_id)
    assert gone.is_deleted and not gone.is_active
    assert gone.full_name == 'Deleted User'
    assert 'dev' not in gone.email.split('@')[0].replace('deleted', '')
    assert not gone.check_password('secret123')
    assert gone.session_version != old_version
    assert ProjectMembership.query.filter_by(user_id=dev_id).count() == 0
    assert db.session.get(Issue, issue_id).assignee_id is None
    # History is untouched, and the removal itself is recorded.
    assert Activity.query.filter_by(actor_id=dev_id, details='did some work').count() == 1
    assert Activity.query.filter(Activity.details.like(f'%member #{dev_id}%')).count() == 1


def test_member_can_remove_own_account_and_email_is_free_again(client, audited):
    dev_id = audited['dev'].id
    login(client, 'dev@test.dev')

    res = client.post('/profile/delete', data={'confirm_password': 'secret123'}, follow_redirects=True)

    assert res.status_code == 200
    assert b'Your account has been deleted' in res.data
    assert User.query.filter_by(email='dev@test.dev').first() is None
    assert db.session.get(User, dev_id).is_deleted


def test_removed_member_is_hidden_and_cannot_be_reactivated(client, audited):
    dev, admin = audited['dev'], audited['admin']
    dev_id = dev.id
    delete_member_account(dev, actor_user=admin)
    login(client, 'admin@test.dev')

    assert b'deleted_user_' not in client.get('/admin/users').data
    assert client.post(f'/admin/users/{dev_id}/toggle-active').status_code == 404
    assert client.get(f'/admin/users/{dev_id}/edit').status_code == 404
    assert client.post(f'/admin/users/{dev_id}/delete').status_code == 404


def test_seed_merges_legacy_account_that_has_audit_history(app):
    from seed import seed_database
    seed_database()
    ensure_audit_triggers()
    legacy = User(username='dev_akash', email='akash@intellitrack.dev', password_hash='x',
                  first_name='Akash', last_name='Kumar', role=User.ROLE_DEVELOPER, is_active=True)
    db.session.add(legacy)
    db.session.flush()
    issue = Issue.query.order_by(Issue.id).first()
    issue.assignee_id = legacy.id
    db.session.add(Activity(actor_id=legacy.id, issue_id=issue.id,
                            event_type=Activity.EVT_USER_UPDATED, details='old history'))
    db.session.commit()
    legacy_id = legacy.id

    seed_database()
    seed_database()

    assert User.query.filter_by(email='akash@intellitrack.dev').first() is None
    assert db.session.get(User, legacy_id).is_deleted
    assert Activity.query.filter_by(actor_id=legacy_id, details='old history').count() == 1
    assert Issue.query.filter_by(assignee_id=legacy_id).count() == 0
    assert len([u for u in User.query.all() if not u.is_deleted]) == 6
