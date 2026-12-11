"""Tests for admin deletion of members and member self-deletion (admin protected)."""

from extensions import db
from models.user import User
from models.issue import Issue
from models.comment import Comment
from models.notification import Notification
from tests.conftest import login


def test_admin_can_delete_member_and_preserve_issues(client, sample_data):
    dev_id = sample_data['dev'].id
    rep_id = sample_data['reporter'].id
    issue2_id = sample_data['issue2'].id
    issue1_id = sample_data['issue1'].id

    # Add comment and notification for reporter to verify FK cleanup/reassignment
    comment = Comment(issue_id=issue1_id, author_id=rep_id, body='Repro confirmed')
    notif = Notification(user_id=rep_id, issue_id=issue1_id, message='Update')
    db.session.add_all([comment, notif])
    db.session.commit()

    login(client, 'admin@test.dev')

    # Admin deletes developer (assigned to CORE-2)
    res_dev = client.post(f'/admin/users/{dev_id}/delete', follow_redirects=True)
    assert res_dev.status_code == 200
    assert b'has been permanently deleted' in res_dev.data
    assert db.session.get(User, dev_id) is None
    assert db.session.get(Issue, issue2_id).assignee_id is None

    # Admin deletes reporter (reporter of CORE-1 and CORE-2, has comment + notification)
    res_rep = client.post(f'/admin/users/{rep_id}/delete', follow_redirects=True)
    assert res_rep.status_code == 200
    assert b'has been permanently deleted' in res_rep.data
    assert db.session.get(User, rep_id) is None
    assert db.session.get(Issue, issue1_id) is not None
    assert Notification.query.filter_by(user_id=rep_id).count() == 0


def test_admin_cannot_delete_admin_account(client, sample_data):
    admin = sample_data['admin']
    other_admin = User(
        username='admin_two',
        email='admin2@test.dev',
        password_hash=admin.password_hash,
        first_name='Second',
        last_name='Admin',
        role=User.ROLE_ADMIN,
        is_active=True,
    )
    db.session.add(other_admin)
    db.session.commit()

    login(client, 'admin@test.dev')

    # Cannot delete another admin
    res_other = client.post(f'/admin/users/{other_admin.id}/delete', follow_redirects=True)
    assert res_other.status_code == 200
    assert b'Administrator accounts cannot be deleted' in res_other.data
    assert db.session.get(User, other_admin.id) is not None

    # Cannot delete self as admin via admin route
    res_self = client.post(f'/admin/users/{admin.id}/delete', follow_redirects=True)
    assert res_self.status_code == 200
    assert b'Administrator accounts cannot be deleted' in res_self.data
    assert db.session.get(User, admin.id) is not None


def test_member_self_deletion_requires_password_and_logs_out(client, sample_data):
    dev_id = sample_data['dev'].id
    issue2_id = sample_data['issue2'].id
    login(client, 'dev@test.dev')

    # Wrong password rejected
    res_bad = client.post('/profile/delete', data={'confirm_password': 'wrong'}, follow_redirects=True)
    assert res_bad.status_code == 200
    assert b'Current password is required to delete your account' in res_bad.data
    assert db.session.get(User, dev_id) is not None

    # Correct password deletes account, unassigns issues, and logs user out
    res_ok = client.post('/profile/delete', data={'confirm_password': 'secret123'}, follow_redirects=True)
    assert res_ok.status_code == 200
    assert b'Your account has been permanently deleted' in res_ok.data
    assert db.session.get(User, dev_id) is None
    assert db.session.get(Issue, issue2_id).assignee_id is None


def test_admin_cannot_self_delete_via_profile(client, sample_data):
    admin_id = sample_data['admin'].id
    login(client, 'admin@test.dev')

    res = client.post('/profile/delete', data={'confirm_password': 'secret123'}, follow_redirects=True)
    assert res.status_code == 200
    assert b'Administrator accounts cannot be deleted' in res.data
    assert db.session.get(User, admin_id) is not None
