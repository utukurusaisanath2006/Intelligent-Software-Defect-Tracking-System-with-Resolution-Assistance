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
