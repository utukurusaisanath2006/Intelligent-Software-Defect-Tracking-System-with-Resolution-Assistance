"""Data behind the "Guide me" walkthrough."""

from extensions import db
from models.assignment import AssignmentLock, TransferRequest
from models.issue import Issue
from models.project import ProjectMembership
from models.user import User
from tests.conftest import TEST_PASSWORD_HASH, login


def _second_dev(data):
    mate = User(username='mate_t', email='mate@test.dev', password_hash=TEST_PASSWORD_HASH,
                first_name='Team', last_name='Mate', role=User.ROLE_DEVELOPER, is_active=True)
    db.session.add(mate)
    db.session.flush()
    db.session.add(ProjectMembership(user_id=mate.id, project_id=data['proj1'].id, role='member'))
    db.session.commit()
    return mate


def _keys(payload, name):
    return [t['key'] for t in payload[name]]


def test_developer_is_offered_own_and_teammate_tickets(client, sample_data):
    mate = _second_dev(sample_data)
    issue1 = sample_data['issue1']
    issue1.assignee_id = mate.id
    issue1.status = Issue.STATUS_ASSIGNED
    db.session.commit()
    login(client, 'dev@test.dev')

    payload = client.get('/api/v1/guide/tickets').get_json()

    assert _keys(payload, 'understand') == ['CORE-2']
    assert _keys(payload, 'handover') == ['CORE-2']
    assert _keys(payload, 'ask') == ['CORE-1']


def test_locked_or_pending_tickets_are_not_offered(client, sample_data):
    mate = _second_dev(sample_data)
    dev, issue1, issue2 = sample_data['dev'], sample_data['issue1'], sample_data['issue2']
    issue1.assignee_id = mate.id
    issue1.status = Issue.STATUS_ASSIGNED
    db.session.add(AssignmentLock(issue_id=issue1.id, locked_by_id=sample_data['admin'].id))
    db.session.add(TransferRequest(issue_id=issue2.id, from_user_id=dev.id, to_user_id=mate.id,
                                   reason='busy', status=TransferRequest.STATUS_PENDING))
    db.session.commit()
    login(client, 'dev@test.dev')

    payload = client.get('/api/v1/guide/tickets').get_json()

    assert payload['handover'] == []
    assert payload['ask'] == []


def test_ticket_hints_show_past_fix_and_suggest_teammate(client, sample_data):
    mate = _second_dev(sample_data)
    db.session.add(Issue(
        issue_key='CORE-9', title='Button alignment off on login form',
        description='CSS alignment issue on mobile button.', issue_type=Issue.TYPE_BUG,
        category='ui_ux', severity=Issue.SEV_MINOR, priority=Issue.PRI_LOW,
        status=Issue.STATUS_RESOLVED, resolution_notes='Used flexbox centring.',
        project_id=sample_data['proj1'].id, reporter_id=sample_data['reporter'].id,
    ))
    db.session.commit()
    login(client, 'dev@test.dev')

    payload = client.get('/api/v1/guide/tickets/CORE-2').get_json()

    assert payload['past_fixes'][0]['key'] == 'CORE-9'
    assert payload['past_fixes'][0]['notes'] == 'Used flexbox centring.'
    assert payload['teammate']['id'] == mate.id
    assert payload['my_fit']['of'] == 2


def test_reporter_gets_no_developer_ranking(client, sample_data):
    _second_dev(sample_data)
    login(client, 'reporter@test.dev')

    payload = client.get('/api/v1/guide/tickets/CORE-2').get_json()

    assert payload['teammate'] is None and payload['my_fit'] is None
    assert client.get('/api/v1/guide/tickets').get_json()['handover'] == []


def test_hints_refuse_other_projects(client, sample_data):
    login(client, 'dev@test.dev')

    assert client.get('/api/v1/guide/tickets/SEC-1').status_code == 403
    assert client.get('/api/v1/guide/tickets/CORE-404').status_code == 404


def test_guide_button_is_loaded_for_reporter_and_developer_only(client, sample_data):
    for email, expected in [('reporter@test.dev', True), ('dev@test.dev', True),
                            ('admin@test.dev', False)]:
        client.post('/auth/logout')
        login(client, email)
        page = client.get('/issues/', follow_redirects=True)
        assert (b'js/guide.js' in page.data) is expected, email
