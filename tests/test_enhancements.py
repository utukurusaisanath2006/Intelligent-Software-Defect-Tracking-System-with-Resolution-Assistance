"""Tests for Kanban board, ML feedback tracking, SLA alerts, @mentions, notification prefs, and CSV import."""

import io
from datetime import datetime, timezone, timedelta
from extensions import db
from models.issue import Issue
from models.notification import Notification
from models.user import User
from services.analytics_service import AnalyticsService
from tests.conftest import login


def test_sprint_burndown_and_grouped_list_renders_and_transitions(client, sample_data):
    login(client, 'dev@test.dev')
    sprint = sample_data['sprint']
    res = client.get(f'/sprints/{sprint.id}')
    assert res.status_code == 200
    assert b'Sprint Burn-Down' in res.data
    assert b'id="sprintBurndownChart"' in res.data
    assert b'id="sprintGroupBy"' in res.data
    assert b'id="sprintBurndownData"' in res.data
    assert b'kanban-board' not in res.data
    assert b'CORE-2' in res.data

    # Inline status transition via API
    tr = client.post('/api/v1/issues/CORE-2/transition', json={'target_status': 'in_progress'})
    assert tr.status_code == 200
    assert tr.get_json()['new_status'] == 'in_progress'


def test_sprint_burndown_handles_missing_and_equal_dates(client, sample_data):
    from datetime import date
    from models.sprint import Sprint
    from routes.sprints import _build_burndown_data

    login(client, 'admin@test.dev')

    # Missing dates
    s_none = Sprint(name='No Dates', project_id=sample_data['proj1'].id, start_date=None, end_date=None)
    db.session.add(s_none)
    db.session.commit()
    res_none = client.get(f'/sprints/{s_none.id}')
    assert res_none.status_code == 200
    data_none = _build_burndown_data(s_none, [])
    assert data_none['dates_estimated'] is True
    assert len(data_none['labels']) == len(data_none['ideal']) == len(data_none['actual'])
    assert data_none['summary']['days_left'] is None

    # Equal start_date and end_date
    today = date.today()
    s_eq = Sprint(name='One Day', project_id=sample_data['proj1'].id, start_date=today, end_date=today)
    db.session.add(s_eq)
    db.session.commit()
    res_eq = client.get(f'/sprints/{s_eq.id}')
    assert res_eq.status_code == 200
    data_eq = _build_burndown_data(s_eq, [])
    assert len(data_eq['labels']) == 2
    assert data_eq['ideal'] == [0, 0]
    assert data_eq['summary']['days_left'] == 0


def test_ml_feedback_tracking_and_analytics_metric(client, sample_data):
    login(client, 'dev@test.dev')
    res = client.post('/issues/new', data={
        'project_id': sample_data['proj1'].id,
        'title': 'NullPointerException crash in checkout production API',
        'description': 'Production outage for all users',
        'issue_type': 'bug',
        'severity': 'trivial',
        'priority': 'low',
    }, follow_redirects=True)
    assert res.status_code == 200
    created = Issue.query.filter(Issue.title.contains('NullPointerException')).one()
    assert created.predicted_severity == Issue.SEV_CRITICAL
    assert created.severity == Issue.SEV_TRIVIAL

    stats = AnalyticsService.get_ml_feedback_stats(sample_data['proj1'].id)
    assert stats['total_tracked'] == 1
    assert stats['overrides'] == 1
    assert stats['agreement_rate'] == 0.0

    client.post('/auth/logout')
    login(client, 'admin@test.dev')
    analytics_res = client.get('/admin/analytics')
    assert analytics_res.status_code == 200
    assert b'ML Severity Agreement' in analytics_res.data


def test_sla_status_calculations_and_badges(client, sample_data):
    issue = sample_data['issue2']  # minor -> 168h target
    assert issue.sla_status['state'] == 'on_track'

    issue.severity = Issue.SEV_CRITICAL
    issue.created_at = datetime.now(timezone.utc).replace(tzinfo=None) - timedelta(hours=20)
    db.session.commit()
    assert issue.sla_status['state'] == 'due_soon'

    issue.created_at = datetime.now(timezone.utc).replace(tzinfo=None) - timedelta(hours=30)
    db.session.commit()
    assert issue.sla_status['state'] == 'breached'
    assert 'SLA Breached' in issue.sla_status['label']

    login(client, 'dev@test.dev')
    dash = client.get('/developer/dashboard')
    assert b'SLA Breached' in dash.data


def test_comment_mentions_and_notification_preferences(client, sample_data):
    dev = sample_data['dev']
    # Reporter mentions @dev_t on CORE-1 (which is unassigned)
    login(client, 'reporter@test.dev')
    client.post('/issues/CORE-1/comment', data={
        'body': f'Hey @{dev.username}, could you take a look at this stack trace?'
    }, follow_redirects=True)
    mention_notif = Notification.query.filter_by(user_id=dev.id, issue_id=sample_data['issue1'].id).first()
    assert mention_notif is not None
    assert 'mentioned you' in mention_notif.message

    # Dev disables comment notifications in /profile/
    client.post('/auth/logout')
    login(client, 'dev@test.dev')
    pref_res = client.post('/profile/', data={
        'first_name': dev.first_name,
        'last_name': dev.last_name,
        'username': dev.username,
        'email': dev.email,
        'notify_assigned': '1',
        'notify_status': '1',
        'notify_transfer': '1',
        # notify_comment omitted -> False
    }, follow_redirects=True)
    assert pref_res.status_code == 200
    db.session.refresh(dev)
    assert dev.notify_comment is False

    before_count = Notification.query.filter_by(user_id=dev.id).count()
    client.post('/auth/logout')
    login(client, 'reporter@test.dev')
    client.post('/issues/CORE-1/comment', data={
        'body': f'@{dev.username} checking again'
    }, follow_redirects=True)
    assert Notification.query.filter_by(user_id=dev.id).count() == before_count


def test_admin_csv_bulk_import(client, sample_data):
    login(client, 'admin@test.dev')
    csv_bytes = (
        b'title,description,issue_type,component\n'
        b'Database deadlock on checkout,Timeout in production payment table,bug,Payments\n'
        b'Dark mode toggle misaligned,Minor alignment issue on settings,enhancement,UI\n'
    )
    res = client.post('/admin/issues/import', data={
        'project_id': sample_data['proj1'].id,
        'csv_file': (io.BytesIO(csv_bytes), 'import.csv'),
    }, content_type='multipart/form-data', follow_redirects=True)
    assert res.status_code == 200
    assert b'Successfully imported 2 issue(s)' in res.data
    imported1 = Issue.query.filter_by(title='Database deadlock on checkout').one()
    assert imported1.predicted_severity is not None
    assert imported1.assignee_id == sample_data['dev'].id
