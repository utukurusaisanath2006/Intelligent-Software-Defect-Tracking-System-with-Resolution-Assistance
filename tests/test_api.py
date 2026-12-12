"""REST API v1, Classification Service, Resolution Assistant, and Analytics tests."""

from datetime import datetime

from extensions import db
from models.activity import Activity
from models.comment import Comment

from services.classification_service import ClassificationService
from services.resolution_assistant import ResolutionAssistant
from services.analytics_service import AnalyticsService
from tests.conftest import login


def test_api_issues_and_search(client, sample_data):
    login(client, 'dev@test.dev')
    res = client.get('/api/v1/issues')
    assert res.status_code == 200
    payload = res.get_json()
    assert payload['success'] is True
    assert payload['total_items'] == 2  # Only CORE issues, not SEC

    search = client.get('/api/v1/search?q=deadlock')
    sdata = search.get_json()
    assert sdata['success'] is True
    assert len(sdata['data']) == 1
    assert sdata['data'][0]['issue_key'] == 'CORE-1'


def test_api_classify_endpoint(client, sample_data):
    login(client, 'reporter@test.dev')
    res = client.post('/api/v1/classify', json={
        'title': 'SQL injection vulnerability in login password auth',
        'description': 'Critical security breach allowing unauthorized access in production',
        'issue_type': 'bug',
    })
    assert res.status_code == 200
    data = res.get_json()['data']
    assert data['suggested_severity'] == 'critical'
    assert data['suggested_priority'] == 'urgent'
    assert data['suggested_category'] in ['security', 'authentication']


def test_api_suggestions_and_404(client, sample_data):
    login(client, 'dev@test.dev')
    res = client.get('/api/v1/issues/CORE-1/suggestions')
    assert res.status_code == 200
    data = res.get_json()['data']
    assert len(data['debugging_steps']) > 0
    assert data['classification']['suggested_category'] == 'database'

    missing = client.get('/api/v1/issues/NOPE-999')
    assert missing.status_code == 404
    assert missing.get_json()['success'] is False


def test_api_analytics_charts_and_csv_export(client, sample_data):
    login(client, 'admin@test.dev')
    for chart in ['status', 'severity', 'category', 'timeline']:
        res = client.get(f'/api/v1/analytics/charts/{chart}')
        assert res.status_code == 200
        j = res.get_json()
        assert j['success'] is True
        assert 'labels' in j['data'] and 'values' in j['data']

    bad = client.get('/api/v1/analytics/charts/unknown')
    assert bad.status_code == 400

    csv_res = client.get('/admin/analytics/export')
    assert csv_res.status_code == 200
    assert 'text/csv' in csv_res.content_type
    assert b'Issue Key,Title' in csv_res.data
    assert b'CORE-1' in csv_res.data


def test_analytics_service_calculations(app, sample_data):
    stats = AnalyticsService.get_overview_stats()
    assert stats['total_issues'] == 3
    assert stats['critical_issues'] == 2
    assert stats['active_projects'] == 2

    health = AnalyticsService.get_backlog_health()
    assert health['total_open'] == 3
    assert health['unassigned'] == 2

    sprint_metrics = AnalyticsService.get_sprint_metrics(sample_data['sprint'].id)
    assert sprint_metrics['total_issues'] == 1
    assert sprint_metrics['completed'] == 0

def test_analytics_blocks_unauthorized_project(client, sample_data):
    """Users must not access analytics of projects they don't belong to."""

    login(client, 'dev@test.dev')

    restricted_project_id = sample_data['proj2'].id

    response = client.get(
        f'/api/v1/analytics/overview?project_id={restricted_project_id}'
    )

    assert response.status_code == 403

    payload = response.get_json()

    assert payload['success'] is False
    assert payload['error'] == 'Forbidden'


def test_analytics_only_returns_accessible_projects(client, sample_data):
    """Unfiltered analytics must exclude inaccessible projects."""

    login(client, 'dev@test.dev')

    response = client.get('/api/v1/analytics/overview')

    assert response.status_code == 200

    payload = response.get_json()

    assert payload['success'] is True
    assert payload['data']['total_issues'] == 2
    assert payload['data']['active_projects'] == 1


def test_analytics_resolution_time_endpoint(client, sample_data):
    """Resolution metrics endpoint should return valid statistics."""

    login(client, 'admin@test.dev')

    response = client.get(
        '/api/v1/analytics/resolution-times'
    )

    assert response.status_code == 200

    payload = response.get_json()

    assert payload['success'] is True

    metrics = payload['data']

    assert 'avg_hours' in metrics
    assert 'median_hours' in metrics
    assert 'min_hours' in metrics
    assert 'max_hours' in metrics
    assert 'count' in metrics


def test_analytics_invalid_project_id(client, sample_data):
    """Invalid project identifiers must be rejected."""

    login(client, 'admin@test.dev')

    response = client.get(
        '/api/v1/analytics/overview?project_id=invalid'
    )

    assert response.status_code == 400
    assert response.get_json()['success'] is False


def test_analytics_invalid_timeline_range(client, sample_data):
    """Timeline range must remain between 1 and 365 days."""

    login(client, 'admin@test.dev')

    response = client.get(
        '/api/v1/analytics/charts/timeline?days=500'
    )

    assert response.status_code == 400

    payload = response.get_json()

    assert payload['success'] is False

def test_analytics_lifecycle_chart(client, sample_data):
    """Lifecycle chart should return daily reported and resolved counts."""

    login(client, 'admin@test.dev')

    response = client.get(
        '/api/v1/analytics/charts/lifecycle?days=30'
    )

    assert response.status_code == 200

    payload = response.get_json()

    assert payload['success'] is True

    data = payload['data']

    assert 'labels' in data
    assert 'reported_values' in data
    assert 'resolved_values' in data

    assert len(data['labels']) == 30
    assert len(data['reported_values']) == 30
    assert len(data['resolved_values']) == 30


def test_analytics_lifecycle_invalid_range(client, sample_data):
    """Lifecycle chart must reject invalid date ranges."""

    login(client, 'admin@test.dev')

    for days in ['abc', '0', '366']:
        response = client.get(
            f'/api/v1/analytics/charts/lifecycle?days={days}'
        )

        assert response.status_code == 400
        assert response.get_json()['success'] is False


def test_analytics_lifecycle_blocks_unauthorized_project(client, sample_data):
    """Lifecycle chart must enforce project-level access."""

    login(client, 'dev@test.dev')

    restricted_project_id = sample_data['proj2'].id

    response = client.get(
        '/api/v1/analytics/charts/lifecycle'
        f'?project_id={restricted_project_id}'
    )

    assert response.status_code == 403


def test_analytics_unauthenticated_access(client):
    """Unauthenticated requests must not access analytics."""

    response = client.get('/api/v1/analytics/overview')

    assert response.status_code in (302, 401)


def test_issue_timeline_returns_activities_and_comments(
    client, sample_data
):
    """Timeline should combine activities and comments chronologically."""

    login(client, 'dev@test.dev')

    issue = sample_data['issue1']
    dev = sample_data['dev']
    reporter = sample_data['reporter']

    activity = Activity(
        issue_id=issue.id,
        project_id=issue.project_id,
        actor_id=dev.id,
        event_type=Activity.EVT_STATUS_CHANGED,
        field_name='status',
        old_value='reported',
        new_value='in_progress',
        details='Status changed to In Progress',
        created_at=datetime(2026, 1, 1, 10, 0, 0)
    )

    comment = Comment(
        issue_id=issue.id,
        author_id=reporter.id,
        body='Database issue is still reproducible.',
        created_at=datetime(2026, 1, 1, 11, 0, 0)
    )

    db.session.add_all([activity, comment])
    db.session.commit()

    response = client.get(
        '/api/v1/issues/CORE-1/timeline'
    )

    assert response.status_code == 200

    payload = response.get_json()

    assert payload['success'] is True
    assert payload['issue_key'] == 'CORE-1'
    assert payload['count'] == 2

    timeline = payload['data']

    assert timeline[0]['item_type'] == 'comment'
    assert timeline[1]['item_type'] == 'activity'

    assert timeline[0]['details'] == (
        'Database issue is still reproducible.'
    )

    assert timeline[1]['event_type'] == 'status_changed'


def test_issue_timeline_blocks_unauthorized_project(
    client, sample_data
):
    """Users without project access must not see issue history."""

    login(client, 'outsider@test.dev')

    response = client.get(
        '/api/v1/issues/CORE-1/timeline'
    )

    assert response.status_code == 403
    assert response.get_json()['error'] == 'Forbidden'


def test_issue_timeline_returns_404_for_missing_issue(
    client, sample_data
):
    login(client, 'dev@test.dev')

    response = client.get(
        '/api/v1/issues/UNKNOWN-999/timeline'
    )

    assert response.status_code == 404


def test_issue_timeline_validates_limit(client, sample_data):
    login(client, 'dev@test.dev')

    invalid = client.get(
        '/api/v1/issues/CORE-1/timeline?limit=abc'
    )

    assert invalid.status_code == 400

    excessive = client.get(
        '/api/v1/issues/CORE-1/timeline?limit=200'
    )

    assert excessive.status_code == 400


def test_issue_timeline_requires_login(client, sample_data):
    response = client.get(
        '/api/v1/issues/CORE-1/timeline'
    )

    assert response.status_code in (302, 401)