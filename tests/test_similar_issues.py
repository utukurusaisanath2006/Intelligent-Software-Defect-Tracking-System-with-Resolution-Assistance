"""Unit and REST API tests for ML-powered semantic duplicate & related-issue detection."""

from extensions import db
from models.issue import Issue
from models.project import Project, ProjectMembership
from services.resolution_assistant import ResolutionAssistant, find_similar_issues
from tests.conftest import login


def test_find_similar_issues_ranked_results_and_fields(app, sample_data):
    """High semantic similarity returns ranked matches with expected fields and resolution snippet."""
    proj1 = sample_data['proj1']
    reporter = sample_data['reporter']

    # Add a resolved issue on a distinct topic so its ranking and resolution snippet are unambiguous
    resolved_issue = Issue(
        issue_key='CORE-3',
        title='Stripe webhook HMAC signature verification fails with UTF-8 customer payload',
        description='Incoming webhook endpoint rejects Stripe payload signature with HTTP 400.',
        issue_type=Issue.TYPE_BUG,
        category='security',
        severity=Issue.SEV_CRITICAL,
        priority=Issue.PRI_URGENT,
        status=Issue.STATUS_RESOLVED,
        resolution_notes='Preserved raw request bytes before HMAC-SHA256 verification.',
        project_id=proj1.id,
        reporter_id=reporter.id,
    )
    partial_match = Issue(
        issue_key='CORE-4',
        title='Webhook endpoint timeout when external service is slow',
        description='Webhook delivery retries exceed timeout.',
        issue_type=Issue.TYPE_BUG,
        category='integration',
        severity=Issue.SEV_MINOR,
        priority=Issue.PRI_LOW,
        status=Issue.STATUS_REPORTED,
        project_id=proj1.id,
        reporter_id=reporter.id,
    )
    db.session.add_all([resolved_issue, partial_match])
    db.session.commit()

    results = find_similar_issues(
        project_id=proj1.id,
        title='Stripe webhook HMAC signature verification fails',
        description='Webhook endpoint returns HTTP 400 on UTF-8 customer payload signature.',
    )

    assert len(results) >= 1
    top = results[0]
    assert top['key'] == 'CORE-3'
    assert top['id'] == resolved_issue.id
    assert top['status'] == Issue.STATUS_RESOLVED
    assert top['category'] == 'security'
    assert top['severity'] == Issue.SEV_CRITICAL
    assert 'HMAC-SHA256' in top['resolution_notes']
    assert isinstance(top['similarity_score'], int)
    if len(results) > 1:
        assert top['similarity_score'] >= results[1]['similarity_score']

    # Exclude self omits CORE-3
    excluded = ResolutionAssistant.find_similar_issues(
        project_id=proj1.id,
        title='Stripe webhook HMAC signature verification fails',
        description='Webhook endpoint returns HTTP 400 on UTF-8 customer payload signature.',
        exclude_issue_id=resolved_issue.id,
    )
    assert all(item['id'] != resolved_issue.id for item in excluded)


def test_find_similar_issues_unrelated_and_stopwords_return_empty(app, sample_data):
    """Unrelated text, stop-word-only queries, and empty projects return [] without raising."""
    proj1 = sample_data['proj1']

    assert find_similar_issues(
        project_id=proj1.id,
        title='Quantum telemetry antenna calibration failure',
        description='Satellite gyroscope drift observed in orbit.',
    ) == []

    # Stop words only
    assert find_similar_issues(
        project_id=proj1.id,
        title='the and or is in on',
        description='with for from by of to',
    ) == []

    # Empty project with 0 existing issues
    empty_proj = Project(name='Empty Project', key='EMPT', status=Project.STATUS_ACTIVE)
    db.session.add(empty_proj)
    db.session.commit()

    assert find_similar_issues(
        project_id=empty_proj.id,
        title='Database deadlock on checkout',
    ) == []


def test_find_similar_issues_cross_project_isolation(app, sample_data):
    """Issues from MOBI must not leak into ECOM similarity results."""
    admin = sample_data['admin']

    ecom = Project(name='E-Commerce', key='ECOM', status=Project.STATUS_ACTIVE)
    mobi = Project(name='Mobile App', key='MOBI', status=Project.STATUS_ACTIVE)
    db.session.add_all([ecom, mobi])
    db.session.flush()

    mobi_issue = Issue(
        issue_key='MOBI-10',
        title='Biometric FaceID login prompt crashes on resume',
        description='FaceID authentication crashes when app resumes from background.',
        issue_type=Issue.TYPE_BUG,
        category='authentication',
        severity=Issue.SEV_CRITICAL,
        priority=Issue.PRI_URGENT,
        status=Issue.STATUS_IN_PROGRESS,
        project_id=mobi.id,
        reporter_id=admin.id,
    )
    ecom_issue = Issue(
        issue_key='ECOM-10',
        title='Shopping cart coupon discount calculation rounding error',
        description='Promo code percentage discount rounds down by one cent.',
        issue_type=Issue.TYPE_BUG,
        category='backend_api',
        severity=Issue.SEV_MINOR,
        priority=Issue.PRI_LOW,
        status=Issue.STATUS_REPORTED,
        project_id=ecom.id,
        reporter_id=admin.id,
    )
    db.session.add_all([mobi_issue, ecom_issue])
    db.session.commit()

    # Querying ECOM with MOBI's exact bug text must NOT return MOBI-10
    results = find_similar_issues(
        project_id=ecom.id,
        title='Biometric FaceID login prompt crashes on resume',
        description='FaceID authentication crashes when app resumes from background.',
    )
    assert results == []


def test_api_similar_issues_endpoint_and_rbac(client, sample_data):
    """POST /api/v1/issues/similar enforces auth, validation, and project-level RBAC."""
    proj1 = sample_data['proj1']
    proj2 = sample_data['proj2']  # Reporter does NOT have access to proj2

    # Reporter authorized for proj1
    login(client, 'reporter@test.dev')
    res = client.post('/api/v1/issues/similar', json={
        'project_id': proj1.id,
        'title': 'Database deadlock on checkout transaction',
        'description': 'SQL deadlock during payment commit',
    })
    assert res.status_code == 200
    payload = res.get_json()
    assert 'similar_issues' in payload
    assert len(payload['similar_issues']) >= 1
    assert payload['similar_issues'][0]['key'] == 'CORE-1'

    # Missing required fields -> 400
    bad_res = client.post('/api/v1/issues/similar', json={'project_id': proj1.id, 'title': ''})
    assert bad_res.status_code == 400

    # Unauthorized project -> 403
    forbidden_res = client.post('/api/v1/issues/similar', json={
        'project_id': proj2.id,
        'title': 'Restricted security audit item',
    })
    assert forbidden_res.status_code == 403

    # Outsider with zero project memberships -> 403
    client.post('/auth/logout')
    login(client, 'outsider@test.dev')
    outsider_res = client.post('/api/v1/issues/similar', json={
        'project_id': proj1.id,
        'title': 'Database deadlock on checkout transaction',
    })
    assert outsider_res.status_code == 403
