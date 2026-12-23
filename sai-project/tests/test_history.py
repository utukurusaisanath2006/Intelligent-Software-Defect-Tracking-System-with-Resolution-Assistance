"""Similarity index: who solved similar tickets before, how fast, and what that does to assignment."""

from datetime import timedelta

import pytest

from extensions import db, utcnow
from models.issue import Issue
from services import history_service
from services.assignment_service import AssignmentService
from tests.conftest import login
from tests.test_assignment import _add_dev, _add_issue

NEW = {'title': 'Export to CSV times out for large product catalog',
       'description': 'Downloading the catalog CSV export hangs and times out.'}
OLD = {'title': 'CSV export of large product catalog times out',
       'description': 'Catalog CSV export download hangs until timeout.'}


def _solved(data, key, solver, hours, severity=Issue.SEV_MAJOR, **text):
    issue = _add_issue(data['proj1'], data['reporter'], key, assignee=solver, severity=severity,
                       status=Issue.STATUS_RESOLVED, **(text or OLD))
    issue.created_at = utcnow() - timedelta(hours=hours + 1)
    issue.resolved_at = issue.created_at + timedelta(hours=hours)
    db.session.commit()
    return issue


def _new_issue(data):
    return _add_issue(data['proj1'], data['reporter'], 'CORE-50',
                      status=Issue.STATUS_REPORTED, **NEW)


@pytest.fixture
def team(sample_data):
    solver = _add_dev('solver', sample_data['proj1'])
    other = _add_dev('other', sample_data['proj1'])
    return sample_data, solver, other


def test_fast_past_solver_is_preferred_even_when_busier(team):
    data, solver, other = team
    _solved(data, 'CORE-20', solver, hours=10)
    _add_issue(data['proj1'], data['reporter'], 'CORE-21', 'Unrelated login typo', assignee=solver)

    best = AssignmentService.rank(_new_issue(data))[0]

    assert best['user'].id == solver.id
    assert 'CORE-20' in best['reason']


def test_slow_past_solver_gets_no_preference(team):
    data, solver, other = team
    _solved(data, 'CORE-20', solver, hours=500)  # major target is 72h
    _add_issue(data['proj1'], data['reporter'], 'CORE-21', 'Unrelated login typo', assignee=solver)

    ranking = AssignmentService.rank(_new_issue(data))

    assert ranking[0]['user'].id != solver.id
    entry = next(r for r in ranking if r['user'].id == solver.id)
    assert entry['expertise'] == 0


def test_noise_level_similarity_does_not_beat_a_free_developer(team):
    data, solver, other = team
    _add_issue(data['proj1'], data['reporter'], 'CORE-40', 'Product page footer link colour',
               assignee=solver)

    ranking = AssignmentService.rank(_new_issue(data))

    assert all(r['expertise'] == 0 for r in ranking)
    assert ranking[0]['user'].id != solver.id


def test_similarity_index_lists_solver_and_time(team):
    data, solver, _other = team
    _solved(data, 'CORE-20', solver, hours=10)

    match = history_service.solved_matches(_new_issue(data))[0]

    assert match['issue'].issue_key == 'CORE-20'
    assert match['solver'].id == solver.id
    assert match['hours'] == pytest.approx(10, abs=0.1)
    assert match['typical_hours'] == 72 and match['slow'] is False
    assert 0 < match['similarity'] <= 1


def test_typical_time_is_team_median_once_there_is_enough_history(team):
    data, solver, _other = team
    assert history_service.typical_hours(Issue.SEV_MAJOR) == Issue.SLA_HOURS[Issue.SEV_MAJOR]
    for number, hours in enumerate([4, 6, 100], start=30):
        _solved(data, f'CORE-{number}', solver, hours=hours)

    assert history_service.typical_hours(Issue.SEV_MAJOR) == pytest.approx(6, abs=0.1)


def test_no_matches_when_ml_is_off(app, team):
    data, solver, _other = team
    _solved(data, 'CORE-20', solver, hours=10)
    app.config['USE_ML'] = False

    assert history_service.solved_matches(_new_issue(data)) == []
    assert AssignmentService.rank(Issue.query.filter_by(issue_key='CORE-50').one())


def test_similarity_index_is_shown_to_developers_not_reporters(client, team):
    data, solver, _other = team
    _solved(data, 'CORE-20', solver, hours=10)
    _new_issue(data)

    login(client, 'dev@test.dev')
    page = client.get('/issues/CORE-50').get_data(as_text=True)
    assert 'Similarity Index' in page and 'Solver Dev' in page

    client.post('/auth/logout')
    login(client, 'reporter@test.dev')
    assert 'Similarity Index' not in client.get('/issues/CORE-50').get_data(as_text=True)


# ---------------------------------------------------------- give it back to the earlier developer?

def _verdict(issue):
    return history_service.verdicts(issue, history_service.solved_matches(issue),
                                    AssignmentService.rank(issue))[0]


def test_verdict_yes_for_in_time_solver_who_is_best_fit(team):
    data, solver, _other = team
    _solved(data, 'CORE-20', solver, hours=10)

    verdict = _verdict(_new_issue(data))

    assert verdict['give'] is True
    assert verdict['solver'].id == solver.id and 'CORE-20' in verdict['reason']


def test_verdict_no_for_slow_solver_names_the_alternative(team):
    data, solver, _other = team
    _solved(data, 'CORE-20', solver, hours=500)

    verdict = _verdict(_new_issue(data))

    assert verdict['give'] is False
    assert 'longer than usual' in verdict['reason']


def test_verdict_no_when_solver_is_no_longer_available(team):
    data, solver, _other = team
    _solved(data, 'CORE-20', solver, hours=10)
    issue = _new_issue(data)
    solver.is_active = False
    db.session.commit()

    verdict = _verdict(issue)

    assert verdict['give'] is False
    assert 'no longer' in verdict['reason']


def test_ticket_already_held_by_solver_is_not_counted_against_them(team):
    data, solver, _other = team
    _solved(data, 'CORE-20', solver, hours=10)
    issue = _new_issue(data)
    before = {r['user'].id: r['load'] for r in AssignmentService.rank(issue)}
    issue.assignee_id, issue.status = solver.id, Issue.STATUS_ASSIGNED
    db.session.commit()

    after = {r['user'].id: r['load'] for r in AssignmentService.rank(issue)}

    assert after == before


def test_verdict_is_shown_on_the_ticket(client, team):
    data, solver, _other = team
    _solved(data, 'CORE-20', solver, hours=10)
    _new_issue(data)
    login(client, 'dev@test.dev')

    page = client.get('/issues/CORE-50').get_data(as_text=True)

    assert 'Give it back to Solver Dev?' in page
