"""ML risk analysis: scoring rules and the issue-page panel."""

from models.issue import Issue
from services import risk_service
from services.assignment_service import AssignmentService
from services.classification_service import ClassificationService
from tests.conftest import login


def _analyze(issue):
    classification = ClassificationService.classify_issue(issue.title, issue.description or '',
                                                          issue.component, issue.issue_type)
    return risk_service.analyze(issue, classification, AssignmentService.rank(issue))


def test_risk_levels():
    assert risk_service.risk_level(90) == ('Critical risk', 'critical')
    assert risk_service.risk_level(75) == ('Critical risk', 'critical')
    assert risk_service.risk_level(60) == ('High risk', 'high')
    assert risk_service.risk_level(30) == ('Moderate risk', 'moderate')
    assert risk_service.risk_level(5) == ('Low risk', 'low')


def test_critical_indicator_sets_floor(app, sample_data):
    issue = sample_data['issue1']
    issue.title = 'Checkout crash in production'
    issue.description = 'The service crashes for all users.'
    risk = _analyze(issue)
    assert 'crash' in risk['critical_hits'] and 'production' in risk['critical_hits']
    assert risk['score'] >= risk_service.ESCALATION_FLOOR
    assert risk['level'] == 'critical'


def test_model_probabilities_and_comparison(app, sample_data):
    risk = _analyze(sample_data['issue1'])
    assert risk['probabilities'] is not None
    assert [p['severity'] for p in risk['probabilities']] == risk_service.SEVERITY_ORDER
    assert abs(sum(p['probability'] for p in risk['probabilities']) - 1.0) < 0.01
    assert risk['compared'] == 1  # CORE has two issues; SEC is a separate project
    assert risk['team'] and risk['team'][0]['name'] == 'Dev Engineer'
    assert 0 <= risk['score'] <= 100


def test_fallback_without_ml(app, sample_data):
    app.config['USE_ML'] = False
    issue = sample_data['issue2']  # minor, no critical words
    risk = _analyze(issue)
    assert risk['probabilities'] is None
    assert risk['basis'] == 'stored severity'
    assert risk['score'] == risk_service.FALLBACK_SCORE[Issue.SEV_MINOR]
    assert risk['compared'] == 0


def test_panel_shown_to_developer_not_reporter(client, sample_data):
    login(client, 'dev@test.dev')
    html = client.get('/issues/CORE-1').get_data(as_text=True)
    assert 'id="risk-card"' in html and 'ML Risk Analysis' in html
    assert 'Severity model' in html and 'Team workload' in html
    client.post('/auth/logout')
    login(client, 'reporter@test.dev')
    assert 'id="risk-card"' not in client.get('/issues/CORE-1').get_data(as_text=True)


def test_resolution_assistance_hidden_from_reporter(client, sample_data):
    login(client, 'dev@test.dev')
    assert 'Resolution Assistance' in client.get('/issues/CORE-1').get_data(as_text=True)
    assert client.get('/api/v1/issues/CORE-1/suggestions').status_code == 200
    client.post('/auth/logout')
    login(client, 'reporter@test.dev')
    assert 'Resolution Assistance' not in client.get('/issues/CORE-1').get_data(as_text=True)
    assert client.get('/api/v1/issues/CORE-1/suggestions').status_code == 403
