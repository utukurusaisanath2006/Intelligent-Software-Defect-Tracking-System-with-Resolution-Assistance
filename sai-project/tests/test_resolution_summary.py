"""Expected/actual results are no longer asked up front; a resolved ticket shows them built from its fix."""

from extensions import db
from models.issue import Issue
from tests.conftest import login


def _resolve(issue, notes='Added a null check before reading the config.', cause='Config was read before it loaded.'):
    issue.status = Issue.STATUS_RESOLVED
    issue.resolution_notes = notes
    issue.root_cause = cause
    db.session.commit()


def test_report_form_no_longer_asks_expected_or_actual(client, sample_data):
    login(client, 'reporter@test.dev')
    page = client.get('/issues/new').get_data(as_text=True)
    assert 'expected_result' not in page and 'actual_result' not in page
    assert 'steps_to_reproduce' not in page


def test_resolved_ticket_shows_summary_built_from_the_fix(client, sample_data):
    issue = sample_data['issue1']
    _resolve(issue)
    login(client, 'dev@test.dev')
    page = client.get(f'/issues/{issue.issue_key}').get_data(as_text=True)
    assert 'Expected and Actual Result' in page
    assert 'Actual result (as reported)' in page and issue.title in page
    assert 'Expected result (after the fix)' in page
    assert 'Added a null check before reading the config.' in page
    assert 'Config was read before it loaded.' in page


def test_open_ticket_has_no_summary_yet(client, sample_data):
    issue = sample_data['issue1']
    issue.status = Issue.STATUS_IN_PROGRESS
    db.session.commit()
    login(client, 'dev@test.dev')
    page = client.get(f'/issues/{issue.issue_key}').get_data(as_text=True)
    assert 'Expected and Actual Result' not in page


def test_developer_gets_steps_to_follow_from_similar_fixed_tickets(client, sample_data):
    issue = sample_data['issue1']
    solved = Issue(
        issue_key='CORE-90', title='Database deadlock on checkout transaction',
        description='SQL deadlock occurs under heavy load during payment commit.',
        issue_type=Issue.TYPE_BUG, category='database', severity=Issue.SEV_MAJOR,
        priority=Issue.PRI_HIGH, status=Issue.STATUS_RESOLVED,
        project_id=issue.project_id, reporter_id=issue.reporter_id,
        root_cause='Two writers locked the same rows in a different order.',
        resolution_notes='Locked the rows in one fixed order.',
    )
    db.session.add(solved)
    db.session.commit()
    login(client, 'dev@test.dev')
    page = client.get(f'/issues/{issue.issue_key}').get_data(as_text=True)
    assert 'Steps to Follow' in page
    assert 'Locked the rows in one fixed order.' in page
    assert 'CORE-90' in page
    assert 'standard check' in page


def test_reporter_does_not_see_the_developer_steps(client, sample_data):
    login(client, 'reporter@test.dev')
    page = client.get(f"/issues/{sample_data['issue1'].issue_key}").get_data(as_text=True)
    assert 'Steps to Follow' not in page
