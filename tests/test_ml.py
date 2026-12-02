"""Tests for the NLP / ML layer: similarity retrieval, severity model, fallbacks, train/serve parity."""

import pytest

from extensions import db
from models.issue import Issue
from services import ml_service
from services.classification_service import ClassificationService
from services.issue_service import IssueService


def _add_issue(data, key, title, description='', project='proj1'):
    issue = Issue(issue_key=key, title=title, description=description,
                  project_id=data[project].id, reporter_id=data['reporter'].id)
    db.session.add(issue)
    db.session.commit()
    return issue


# ----------------------------------------------------------------- similarity
def test_similarity_ranks_near_duplicate_first(app, sample_data):
    dup = _add_issue(sample_data, 'CORE-10', 'Deadlock during checkout payment transaction',
                     'SQL deadlock under heavy load while committing a payment.')
    results = IssueService.get_similar_issues(dup, limit=5)
    assert results and results[0].issue_key == 'CORE-1'
    assert results[0].similarity > 0.15


def test_similarity_stays_inside_the_project(app, sample_data):
    probe = _add_issue(sample_data, 'CORE-11', 'Restricted security audit item', 'Confidential details.')
    assert 'SEC-1' not in [r.issue_key for r in IssueService.get_similar_issues(probe)]


def test_unrelated_text_returns_no_matches(app, sample_data):
    probe = _add_issue(sample_data, 'CORE-13', 'Quarterly invoice export colour palette',
                       'Marketing wants a pastel theme for printed invoices.')
    keys = [r.issue_key for r in IssueService.get_similar_issues(probe)]
    assert 'CORE-1' not in keys


def test_keyword_fallback_when_ml_disabled(app, sample_data):
    app.config['USE_ML'] = False
    probe = _add_issue(sample_data, 'CORE-12', 'Checkout deadlock again', 'Database deadlock on checkout.')
    assert ml_service.find_similar(probe) is None
    assert any(r.issue_key == 'CORE-1' for r in IssueService.get_similar_issues(probe))
    assert ml_service.predict_severity('anything', 'at all') is None


# ------------------------------------------------------------- severity model
def test_artifact_is_shipped_and_documented():
    info = ml_service.model_info()
    assert info is not None, 'ml_artifacts/severity_model.joblib is missing or failed to load'
    assert info['weights']['alpha'] in (0.25, 0.5, 0.75, 1.0)
    assert info['labels'] == ['critical', 'major', 'minor', 'trivial']
    assert 0 < info['test']['macro_f1'] < 1


def test_prediction_shape(app, sample_data):
    pred = ml_service.predict_severity('NullPointerException when reading config on startup',
                                       'Stack trace attached; service fails to start.')
    assert pred is not None
    assert pred['severity'] in {'critical', 'major', 'minor', 'trivial'}
    assert 0 < pred['score'] <= 1
    assert abs(sum(pred['probabilities'].values()) - 1) < 0.01


def test_classification_uses_model_and_reports_source(app, sample_data):
    result = ClassificationService.classify_issue(
        'NullPointerException when reading config on startup', 'Stack trace attached.')
    assert result['severity_source'] in {'ml', 'rules_escalation'}
    assert result['ml_severity'] is not None
    assert 'score' in result['severity_reason'] or 'escalated' in result['severity_reason']


def test_critical_keyword_always_escalates(app, sample_data):
    result = ClassificationService.classify_issue(
        'Security breach: system down in production', 'All users affected, data loss reported.')
    assert result['suggested_severity'] == 'critical'
    assert result['severity_source'] in {'rules', 'rules_escalation'}
    assert result['suggested_priority'] == 'urgent'


def test_rules_only_when_ml_disabled(app):
    app.config['USE_ML'] = False
    result = ClassificationService.classify_issue('Typo on the about page', 'Cosmetic spelling mistake.')
    assert result['severity_source'] == 'rules'
    assert result['ml_severity'] is None


def test_training_and_serving_use_the_same_text():
    pytest.importorskip('pandas')
    import sys
    from pathlib import Path
    sys.path.insert(0, str(Path(__file__).resolve().parent.parent / 'ml'))
    import train_severity
    long_text = 'x' * 5000
    assert train_severity.issue_text('Title', long_text) == ml_service.issue_text('Title', long_text)
    assert train_severity.MAX_DESC_CHARS == ml_service.MAX_DESCRIPTION_CHARS
