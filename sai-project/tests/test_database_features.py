"""Tests for issue collaboration, sprint history, and soft deletion."""

from datetime import date, timedelta

import pytest
from sqlalchemy.exc import IntegrityError

from extensions import db
from models.issue import Issue
from models.issue_link import IssueLink, IssueWatcher
from models.label import Label
from models.notification import Notification
from models.snapshot import SprintSnapshot
from services.notification_service import NotificationService
from services.sprint_snapshot_service import SprintSnapshotService
from services.user_service import delete_member_account


def test_project_labels_can_be_reused_but_names_are_unique(app, sample_data):
    project = sample_data['proj1']
    first, second = sample_data['issue1'], sample_data['issue2']
    label = Label(project_id=project.id, name='login')
    first.labels.append(label)
    second.labels.append(label)
    db.session.commit()

    assert first.labels == [label]
    assert second.labels == [label]
    db.session.add(Label(project_id=project.id, name='login'))
    with pytest.raises(IntegrityError):
        db.session.commit()
    db.session.rollback()


def test_issue_links_reject_self_links_and_invalid_types(app, sample_data):
    first, second = sample_data['issue1'], sample_data['issue2']
    db.session.add(IssueLink(
        issue_id=first.id,
        linked_issue_id=second.id,
        link_type=IssueLink.TYPE_BLOCKS,
    ))
    db.session.commit()
    assert first.links.count() == 1
    assert second.incoming_links.count() == 1

    db.session.add(IssueLink(
        issue_id=first.id,
        linked_issue_id=first.id,
        link_type=IssueLink.TYPE_RELATED,
    ))
    with pytest.raises(IntegrityError):
        db.session.commit()
    db.session.rollback()

    db.session.add(IssueLink(
        issue_id=first.id,
        linked_issue_id=second.id,
        link_type='invalid',
    ))
    with pytest.raises(IntegrityError):
        db.session.commit()
    db.session.rollback()


def test_watcher_receives_status_notification(app, sample_data):
    issue = sample_data['issue1']
    watcher = sample_data['dev']
    actor = sample_data['reporter']
    db.session.add(IssueWatcher(issue_id=issue.id, user_id=watcher.id))
    db.session.commit()

    NotificationService.notify_status_change(
        issue, Issue.STATUS_REPORTED, Issue.STATUS_IN_PROGRESS, actor,
    )

    notification = Notification.query.filter_by(
        user_id=watcher.id,
        issue_id=issue.id,
        type=Notification.TYPE_STATUS_CHANGED,
    ).first()
    assert notification is not None
    assert issue.watchers.count() == 1


def test_deleted_account_is_removed_as_issue_watcher(app, sample_data):
    issue = sample_data['issue1']
    user = sample_data['dev']
    db.session.add(IssueWatcher(issue_id=issue.id, user_id=user.id))
    db.session.commit()

    delete_member_account(user, actor_user=sample_data['admin'])

    assert IssueWatcher.query.filter_by(user_id=user.id).count() == 0


def test_soft_deleted_issues_are_hidden_unless_explicitly_included(app, sample_data):
    issue = sample_data['issue1']
    issue.soft_delete()
    db.session.commit()

    assert issue.is_deleted
    assert Issue.query.filter_by(id=issue.id).first() is None
    assert Issue.query.execution_options(include_deleted=True).filter_by(
        id=issue.id,
    ).first() is not None
    issue_id = issue.id
    db.session.expunge(issue)
    assert db.session.get(Issue, issue_id) is None

    issue = Issue.query.execution_options(include_deleted=True).filter_by(id=issue_id).one()
    issue.restore()
    db.session.commit()
    assert Issue.query.filter_by(id=issue.id).first() is issue


def test_issue_trash_is_admin_only_and_restorable(client, sample_data):
    admin = sample_data['admin']
    issue = sample_data['issue1']
    assert client.post('/auth/login', data={
        'email': admin.email,
        'password': 'secret123',
    }).status_code == 302

    response = client.post(f'/issues/{issue.issue_key}/delete')
    assert response.status_code == 302
    assert client.get(f'/issues/{issue.issue_key}').status_code == 404
    assert b'CORE-1' in client.get('/issues/trash').data

    response = client.post(f'/issues/{issue.issue_key}/restore')
    assert response.status_code == 302
    assert client.get(f'/issues/{issue.issue_key}').status_code == 200


def test_issue_collaboration_routes_enforce_project_scope(client, sample_data):
    reporter = sample_data['reporter']
    first, second = sample_data['issue1'], sample_data['issue2']
    assert client.post('/auth/login', data={
        'email': reporter.email,
        'password': 'secret123',
    }).status_code == 302

    response = client.post(f'/issues/{first.issue_key}/labels', data={
        'name': 'needs-review',
        'color': '#336699',
    })
    assert response.status_code == 302
    assert [label.name for label in first.labels] == ['needs-review']

    response = client.post(f'/issues/{first.issue_key}/links', data={
        'linked_issue_key': second.issue_key,
        'link_type': IssueLink.TYPE_RELATED,
    })
    assert response.status_code == 302
    assert first.links.count() == 1

    response = client.post(f'/issues/{first.issue_key}/watch', data={'action': 'watch'})
    assert response.status_code == 302
    assert IssueWatcher.query.filter_by(
        issue_id=first.id,
        user_id=reporter.id,
    ).count() == 1

    assert client.post(f'/issues/{first.issue_key}/delete').status_code == 403


def test_active_issue_detail_ignores_links_to_deleted_issues(client, sample_data):
    reporter = sample_data['reporter']
    first, second = sample_data['issue1'], sample_data['issue2']
    db.session.add(IssueLink(
        issue_id=first.id,
        linked_issue_id=second.id,
        link_type=IssueLink.TYPE_RELATED,
    ))
    second.soft_delete()
    db.session.commit()
    client.post('/auth/login', data={
        'email': reporter.email,
        'password': 'secret123',
    })

    response = client.get(f'/issues/{first.issue_key}')
    assert response.status_code == 200
    assert second.issue_key.encode() not in response.data


def test_sprint_snapshots_are_idempotent_per_day_and_build_burndown(app, sample_data):
    sprint = sample_data['sprint']
    issue = sample_data['issue1']
    sprint.start_date = date.today() - timedelta(days=2)
    sprint.end_date = date.today() + timedelta(days=8)
    db.session.commit()

    yesterday = SprintSnapshotService.take_snapshot(sprint, date.today() - timedelta(days=1))
    issue.status = Issue.STATUS_RESOLVED
    db.session.commit()
    today = SprintSnapshotService.take_snapshot(sprint, date.today())
    SprintSnapshotService.take_snapshot(sprint, date.today())

    assert yesterday.total_issues >= 1
    assert yesterday.done_issues == 0
    assert today.done_issues == 1
    assert SprintSnapshot.query.filter_by(sprint_id=sprint.id).count() == 2
    rows = SprintSnapshotService.get_burndown(sprint)
    assert len(rows) == 2
    assert rows[0]['ideal'] is not None
