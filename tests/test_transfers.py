"""Developer transfer requests and admin-forced (locked) assignments."""

from extensions import db
from models.assignment import AssignmentLock, TransferRequest
from models.issue import Issue
from models.notification import Notification
from models.project import ProjectMembership
from models.user import User
from tests.conftest import TEST_PASSWORD_HASH, login


def _second_dev(sample_data, username='dev2_t'):
    dev2 = User(username=username, email=f'{username}@test.dev', password_hash=TEST_PASSWORD_HASH,
                first_name='Second', last_name='Dev', role=User.ROLE_DEVELOPER, is_active=True)
    db.session.add(dev2)
    db.session.flush()
    db.session.add(ProjectMembership(user_id=dev2.id, project_id=sample_data['proj1'].id, role='member'))
    db.session.commit()
    return dev2


def _request(client, key, to_user, reason='Need database expertise'):
    return client.post(f'/issues/{key}/transfer', data={'to_user_id': to_user.id, 'reason': reason},
                       follow_redirects=True)


def _pending(issue):
    return TransferRequest.query.filter_by(issue_id=issue.id, status='pending').first()


# ------------------------------------------------------------------ transfers

def test_assignee_requests_and_target_accepts(client, sample_data):
    dev2 = _second_dev(sample_data)
    issue = sample_data['issue2']  # assigned to dev

    login(client, 'dev@test.dev')
    res = _request(client, 'CORE-2', dev2)
    assert b'Transfer request sent' in res.data
    req = _pending(issue)
    assert req.from_user_id == sample_data['dev'].id and req.to_user_id == dev2.id
    assert issue.assignee_id == sample_data['dev'].id  # nothing moves until accepted
    assert Notification.query.filter_by(user_id=dev2.id, issue_id=issue.id).count() == 1

    client.post('/auth/logout')
    login(client, 'dev2_t@test.dev')
    res = client.post(f'/issues/CORE-2/transfer/{req.id}/accept', follow_redirects=True)
    assert b'You now own CORE-2' in res.data
    db.session.refresh(issue)
    db.session.refresh(req)
    assert issue.assignee_id == dev2.id
    assert req.status == 'accepted'


def test_target_can_decline(client, sample_data):
    dev2 = _second_dev(sample_data)
    login(client, 'dev@test.dev')
    _request(client, 'CORE-2', dev2)
    req = _pending(sample_data['issue2'])
    client.post('/auth/logout')
    login(client, 'dev2_t@test.dev')
    client.post(f'/issues/CORE-2/transfer/{req.id}/decline', data={'note': 'Fully booked'})
    db.session.refresh(req)
    assert req.status == 'declined'
    assert req.response_note == 'Fully booked'
    assert sample_data['issue2'].assignee_id == sample_data['dev'].id


def test_requester_can_cancel(client, sample_data):
    dev2 = _second_dev(sample_data)
    login(client, 'dev@test.dev')
    _request(client, 'CORE-2', dev2)
    req = _pending(sample_data['issue2'])
    client.post(f'/issues/CORE-2/transfer/{req.id}/cancel')
    db.session.refresh(req)
    assert req.status == 'cancelled'


def test_only_the_target_can_accept(client, sample_data):
    dev2 = _second_dev(sample_data)
    login(client, 'dev@test.dev')
    _request(client, 'CORE-2', dev2)
    req = _pending(sample_data['issue2'])
    res = client.post(f'/issues/CORE-2/transfer/{req.id}/accept', follow_redirects=True)  # requester tries
    assert b'Only the developer it was sent to' in res.data
    assert _pending(sample_data['issue2']) is not None


def test_non_assignee_cannot_request_transfer(client, sample_data):
    dev2 = _second_dev(sample_data)
    login(client, 'dev2_t@test.dev')
    res = _request(client, 'CORE-2', dev2)
    assert b'Only the current assignee' in res.data
    assert _pending(sample_data['issue2']) is None


def test_reason_is_required_and_one_pending_at_a_time(client, sample_data):
    dev2 = _second_dev(sample_data)
    dev3 = _second_dev(sample_data, 'dev3_t')
    login(client, 'dev@test.dev')
    assert b'Give a reason' in _request(client, 'CORE-2', dev2, reason='  ').data
    _request(client, 'CORE-2', dev2)
    assert b'already pending' in _request(client, 'CORE-2', dev3).data


def test_cannot_transfer_to_developer_outside_project(client, sample_data):
    stranger = User(username='str_t', email='str@test.dev', password_hash=TEST_PASSWORD_HASH,
                    first_name='Stran', last_name='Ger', role=User.ROLE_DEVELOPER, is_active=True)
    db.session.add(stranger)
    db.session.commit()
    login(client, 'dev@test.dev')
    assert b'not a developer on this project' in _request(client, 'CORE-2', stranger).data


def test_developer_cannot_reassign_directly(client, sample_data):
    dev2 = _second_dev(sample_data)
    login(client, 'dev@test.dev')
    res = client.post('/issues/CORE-2/assign', data={'assignee_id': dev2.id}, follow_redirects=True)
    assert b'cannot reassign issues directly' in res.data
    db.session.refresh(sample_data['issue2'])
    assert sample_data['issue2'].assignee_id == sample_data['dev'].id


def test_developer_can_pick_up_unassigned_issue(client, sample_data):
    login(client, 'dev@test.dev')
    client.post('/issues/CORE-1/assign', data={'assignee_id': sample_data['dev'].id})
    db.session.refresh(sample_data['issue1'])
    assert sample_data['issue1'].assignee_id == sample_data['dev'].id
    assert sample_data['issue1'].status == Issue.STATUS_ASSIGNED


# --------------------------------------------------------------------- locks

def test_admin_force_assign_locks_and_blocks_transfer(client, sample_data):
    dev2 = _second_dev(sample_data)
    login(client, 'admin@test.dev')
    res = client.post('/issues/CORE-1/force-assign',
                      data={'assignee_id': sample_data['dev'].id, 'reason': 'Owns checkout'},
                      follow_redirects=True)
    assert b'They cannot transfer it' in res.data
    issue = sample_data['issue1']
    db.session.refresh(issue)
    assert issue.assignee_id == sample_data['dev'].id
    lock = AssignmentLock.query.filter_by(issue_id=issue.id).one()
    assert lock.reason == 'Owns checkout'

    client.post('/auth/logout')
    login(client, 'dev@test.dev')
    page = client.get('/issues/CORE-1').get_data(as_text=True)
    assert 'Locked to assignee' in page and 'Request transfer' not in page
    res = _request(client, 'CORE-1', dev2)
    assert b'cannot be transferred' in res.data
    assert _pending(issue) is None


def test_force_assign_cancels_pending_transfer(client, sample_data):
    dev2 = _second_dev(sample_data)
    login(client, 'dev@test.dev')
    _request(client, 'CORE-2', dev2)
    req = _pending(sample_data['issue2'])
    client.post('/auth/logout')
    login(client, 'admin@test.dev')
    client.post('/issues/CORE-2/force-assign', data={'assignee_id': sample_data['dev'].id})
    # Same assignee: request stays pending but can no longer be accepted while locked.
    client.post('/auth/logout')
    login(client, 'dev2_t@test.dev')
    res = client.post(f'/issues/CORE-2/transfer/{req.id}/accept', follow_redirects=True)
    assert b'locked this issue' in res.data
    db.session.refresh(sample_data['issue2'])
    assert sample_data['issue2'].assignee_id == sample_data['dev'].id


def test_admin_reassign_cancels_pending_and_unlock_reopens_transfers(client, sample_data):
    dev2 = _second_dev(sample_data)
    login(client, 'dev@test.dev')
    _request(client, 'CORE-2', dev2)
    req = _pending(sample_data['issue2'])
    client.post('/auth/logout')

    login(client, 'admin@test.dev')
    client.post('/issues/CORE-2/force-assign', data={'assignee_id': dev2.id})
    db.session.refresh(req)
    assert req.status == 'cancelled'  # issue changed hands
    client.post('/issues/CORE-2/unlock')
    assert AssignmentLock.query.count() == 0
    client.post('/auth/logout')

    login(client, 'dev2_t@test.dev')
    _request(client, 'CORE-2', sample_data['dev'], reason='Back to you')
    assert _pending(sample_data['issue2']) is not None


def test_only_admin_can_force_assign_or_unlock(client, sample_data):
    login(client, 'dev@test.dev')
    assert client.post('/issues/CORE-1/force-assign', data={'assignee_id': sample_data['dev'].id}).status_code == 403
    assert client.post('/issues/CORE-1/unlock').status_code == 403


def test_force_assign_requires_project_developer(client, sample_data):
    login(client, 'admin@test.dev')
    res = client.post('/issues/CORE-1/force-assign', data={'assignee_id': sample_data['reporter'].id},
                      follow_redirects=True)
    assert b'Only active developers' in res.data
    assert AssignmentLock.query.count() == 0


def test_reporter_cannot_transfer_or_respond(client, sample_data):
    dev2 = _second_dev(sample_data)
    login(client, 'dev@test.dev')
    _request(client, 'CORE-2', dev2)
    req = _pending(sample_data['issue2'])
    client.post('/auth/logout')
    login(client, 'reporter@test.dev')
    res = client.post(f'/issues/CORE-2/transfer/{req.id}/accept', follow_redirects=True)
    assert b'Only the developer it was sent to' in res.data
    assert b'Only the current assignee' in _request(client, 'CORE-2', dev2).data


# ------------------------------------------------- hand-over requests (claims)

def _ask(client, key, reason='I wrote this module'):
    return client.post(f'/issues/{key}/request-handover', data={'reason': reason}, follow_redirects=True)


def test_developer_asks_assignee_and_assignee_accepts(client, sample_data):
    dev2 = _second_dev(sample_data)
    issue = sample_data['issue2']  # assigned to dev

    login(client, 'dev2_t@test.dev')
    res = _ask(client, 'CORE-2')
    assert b'Request sent to' in res.data
    req = _pending(issue)
    assert req.kind == TransferRequest.KIND_CLAIM
    assert req.from_user_id == dev2.id and req.to_user_id == sample_data['dev'].id
    assert issue.assignee_id == sample_data['dev'].id  # nothing moves until accepted
    assert Notification.query.filter_by(user_id=sample_data['dev'].id, issue_id=issue.id).count() == 1

    # the requester cannot approve their own request
    res = client.post(f'/issues/CORE-2/transfer/{req.id}/accept', follow_redirects=True)
    assert b'Only the developer it was sent to' in res.data

    client.post('/auth/logout')
    login(client, 'dev@test.dev')
    res = client.post(f'/issues/CORE-2/transfer/{req.id}/accept', follow_redirects=True)
    assert b'handed over to Second Dev' in res.data
    db.session.refresh(issue)
    db.session.refresh(req)
    assert issue.assignee_id == dev2.id
    assert req.status == 'accepted'
    assert Notification.query.filter_by(user_id=dev2.id, issue_id=issue.id).count() == 1


def test_assignee_can_decline_a_handover_request(client, sample_data):
    _second_dev(sample_data)
    login(client, 'dev2_t@test.dev')
    _ask(client, 'CORE-2')
    req = _pending(sample_data['issue2'])
    client.post('/auth/logout')
    login(client, 'dev@test.dev')
    client.post(f'/issues/CORE-2/transfer/{req.id}/decline', data={'note': 'Almost done'})
    db.session.refresh(req)
    assert req.status == 'declined'
    assert sample_data['issue2'].assignee_id == sample_data['dev'].id


def test_requester_can_cancel_a_handover_request(client, sample_data):
    _second_dev(sample_data)
    login(client, 'dev2_t@test.dev')
    _ask(client, 'CORE-2')
    req = _pending(sample_data['issue2'])
    client.post(f'/issues/CORE-2/transfer/{req.id}/cancel')
    db.session.refresh(req)
    assert req.status == 'cancelled'


def test_handover_request_rules(client, sample_data):
    _second_dev(sample_data)
    dev3 = _second_dev(sample_data, 'dev3_t')

    login(client, 'dev@test.dev')  # the assignee
    assert b'already yours' in _ask(client, 'CORE-2').data

    client.post('/auth/logout')
    login(client, 'dev2_t@test.dev')
    assert b'Give a reason' in _ask(client, 'CORE-2', reason='  ').data
    assert b'no assignee' in _ask(client, 'CORE-1').data  # unassigned: pick it up instead
    _ask(client, 'CORE-2')

    client.post('/auth/logout')
    login(client, 'dev3_t@test.dev')
    assert b'already pending' in _ask(client, 'CORE-2').data
    assert dev3.id  # used


def test_locked_issue_cannot_be_requested(client, sample_data):
    _second_dev(sample_data)
    login(client, 'admin@test.dev')
    client.post('/issues/CORE-2/force-assign', data={'assignee_id': sample_data['dev'].id})
    client.post('/auth/logout')
    login(client, 'dev2_t@test.dev')
    assert b'cannot be handed over' in _ask(client, 'CORE-2').data
    assert _pending(sample_data['issue2']) is None


def test_outsider_and_reporter_cannot_request_handover(client, sample_data):
    stranger = User(username='str_t', email='str@test.dev', password_hash=TEST_PASSWORD_HASH,
                    first_name='Stran', last_name='Ger', role=User.ROLE_DEVELOPER, is_active=True)
    db.session.add(stranger)
    db.session.commit()
    login(client, 'str@test.dev')
    res = _ask(client, 'CORE-2')
    assert res.status_code == 403 or b'not a developer on this project' in res.data
    assert _pending(sample_data['issue2']) is None

    client.post('/auth/logout')
    login(client, 'reporter@test.dev')
    _ask(client, 'CORE-2')
    assert _pending(sample_data['issue2']) is None


def test_handover_cancelled_if_assignee_changes(client, sample_data):
    dev2 = _second_dev(sample_data)
    login(client, 'dev2_t@test.dev')
    _ask(client, 'CORE-2')
    req = _pending(sample_data['issue2'])
    client.post('/auth/logout')
    login(client, 'admin@test.dev')
    client.post('/issues/CORE-2/assign', data={'assignee_id': dev2.id})
    db.session.refresh(req)
    assert req.status == 'cancelled'


def test_issue_page_shows_request_form_to_other_developers(client, sample_data):
    _second_dev(sample_data)
    login(client, 'dev2_t@test.dev')
    res = client.get('/issues/CORE-2')
    assert b'Request this issue' in res.data
    _ask(client, 'CORE-2')
    res = client.get('/issues/CORE-2')
    assert b'Hand-over requested' in res.data
