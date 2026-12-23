"""Tests for the duplicate-suggestion re-ranker."""

from datetime import datetime, timedelta

from extensions import db
from models.issue import Issue
from services import duplicate_ranker, ml_service
from services.resolution_assistant import ResolutionAssistant

NOW = datetime(2026, 12, 1)

CANDIDATES = [
    (1, 'Dark mode colours wrong on profile page', 'Text is unreadable in the dark theme.', NOW - timedelta(days=40)),
    (2, 'Checkout payment deadlock under load', 'SQL deadlock while committing a payment.', NOW - timedelta(days=2)),
    (3, 'CSV export drops the last row', 'The exported file is missing one record.', NOW - timedelta(days=9)),
]


def test_near_duplicate_is_ranked_first():
    order = duplicate_ranker.rank('Deadlock during checkout payment', 'Payment commit hits a SQL deadlock.',
                                  NOW, CANDIDATES)
    assert order[0] == 2
    assert sorted(order) == [1, 2, 3]


def test_missing_model_means_no_reranking(monkeypatch, tmp_path):
    monkeypatch.setattr(duplicate_ranker, 'MODEL_PATH', tmp_path / 'absent.json')
    monkeypatch.setattr(duplicate_ranker, '_model', None)
    assert duplicate_ranker.rank('Deadlock', 'deadlock', NOW, CANDIDATES) is None


def test_no_candidates_or_no_words():
    assert duplicate_ranker.rank('Deadlock', '', NOW, []) == []
    assert duplicate_ranker.rank('', '', NOW, CANDIDATES) is None


def _add(data, key, title, description):
    issue = Issue(issue_key=key, title=title, description=description,
                  project_id=data['proj1'].id, reporter_id=data['reporter'].id)
    db.session.add(issue)
    db.session.commit()
    return issue


def test_both_searches_follow_the_ranker_order(app, sample_data, monkeypatch):
    first = _add(sample_data, 'CORE-20', 'Checkout payment deadlock under load', 'SQL deadlock on payment.')
    second = _add(sample_data, 'CORE-21', 'Checkout payment deadlock at night', 'SQL deadlock on payment commit.')
    probe = _add(sample_data, 'CORE-22', 'Checkout payment deadlock', 'SQL deadlock on payment.')
    wanted = [second.id, first.id]
    monkeypatch.setattr(duplicate_ranker, 'rank',
                        lambda *a, **k: wanted + [c[0] for c in a[3] if c[0] not in wanted])

    assert [i for i, _ in ml_service.find_similar(probe)][:2] == wanted
    found = ResolutionAssistant.find_similar_issues(
        project_id=probe.project_id, title=probe.title, description=probe.description,
        exclude_issue_id=probe.id)
    assert [m['id'] for m in found][:2] == wanted
