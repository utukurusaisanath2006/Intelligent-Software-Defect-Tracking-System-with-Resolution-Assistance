"""Automatic triage: reporters cannot set severity/priority, and new issues are assigned
to the best-fitting developer by workload and past work."""

from extensions import db
from models.activity import Activity
from models.issue import Issue
from models.project import ProjectMembership
from models.user import User
from services.assignment_service import AssignmentService
from tests.conftest import TEST_PASSWORD_HASH, login


def _add_dev(username, project=None):
    dev = User(username=username, email=f'{username}@test.dev', password_hash=TEST_PASSWORD_HASH,
               first_name=username.title(), last_name='Dev', role=User.ROLE_DEVELOPER, is_active=True)
    db.session.add(dev)
    db.session.flush()
    if project is not None:
        db.session.add(ProjectMembership(user_id=dev.id, project_id=project.id, role='member'))
    db.session.commit()
    return dev


def _add_issue(project, reporter, key, title, description='', assignee=None,
               severity=Issue.SEV_MAJOR, status=Issue.STATUS_IN_PROGRESS, category='other'):
    issue = Issue(issue_key=key, title=title, description=description, issue_type=Issue.TYPE_BUG,
                  category=category, severity=severity, priority=Issue.PRI_HIGH, status=status,
                  project_id=project.id, reporter_id=reporter.id,
                  assignee_id=assignee.id if assignee else None)
    db.session.add(issue)
    db.session.commit()
    return issue


OUTAGE = {
    'title': 'Payment page crashes and customers cannot complete checkout',
    'description': 'The checkout API returns a 500 error in production for all users; orders are not created.',
}


# ----------------------------------------------------------------- reporter triage

def test_reporter_form_hides_severity_and_priority(client, sample_data):
    login(client, 'reporter@test.dev')
    html = client.get('/issues/new').get_data(as_text=True)
    assert 'name="severity"' not in html
    assert 'name="priority"' not in html
    assert 'set automatically' in html


def test_developer_form_keeps_severity_and_priority(client, sample_data):
    login(client, 'dev@test.dev')
    html = client.get('/issues/new').get_data(as_text=True)
    assert 'name="severity"' in html
    assert 'name="priority"' in html


def test_reporter_submitted_severity_is_ignored(client, sample_data):
    login(client, 'reporter@test.dev')
    client.post('/issues/new', data={
        'project_id': sample_data['proj1'].id, 'issue_type': 'bug',
        'severity': 'trivial', 'priority': 'low', **OUTAGE,
    }, follow_redirects=True)
    created = Issue.query.filter_by(title=OUTAGE['title']).one()
    assert created.severity == Issue.SEV_CRITICAL  # "crash" + "production" escalate
    assert created.priority == Issue.PRI_URGENT


def test_reporter_cannot_change_severity_on_edit(client, sample_data):
    login(client, 'reporter@test.dev')
    issue = sample_data['issue1']
    client.post(f'/issues/{issue.issue_key}/update', data={'severity': 'trivial', 'priority': 'low'})
    db.session.refresh(issue)
    assert issue.severity == Issue.SEV_CRITICAL
    assert issue.priority == Issue.PRI_URGENT


# ----------------------------------------------------------------- auto-assignment

def test_new_issue_is_auto_assigned_and_explained(client, sample_data):
    login(client, 'reporter@test.dev')
    res = client.post('/issues/new', data={
        'project_id': sample_data['proj1'].id, 'issue_type': 'bug', **OUTAGE,
    }, follow_redirects=True)
    created = Issue.query.filter_by(title=OUTAGE['title']).one()
    assert created.assignee_id == sample_data['dev'].id  # only developer in CORE
    assert created.status == Issue.STATUS_ASSIGNED
    assert b'assigned to Dev Engineer' in res.data
    activity = Activity.query.filter_by(issue_id=created.id, event_type=Activity.EVT_ASSIGNED).one()
    assert activity.details.startswith('Auto-assigned to Dev Engineer by IntelliTrack')


def test_less_loaded_developer_wins_when_expertise_is_equal(app, sample_data):
    proj, rep = sample_data['proj1'], sample_data['reporter']
    busy = sample_data['dev']  # already holds CORE-2
    free = _add_dev('free', proj)
    _add_issue(proj, rep, 'CORE-10', 'Unrelated crash in reports', assignee=busy, severity=Issue.SEV_CRITICAL)

    issue = _add_issue(proj, rep, 'CORE-11', 'Totally new topic xyzzy', status=Issue.STATUS_REPORTED)
    ranked = AssignmentService.rank(issue)
    assert ranked[0]['user'].id == free.id
    assert ranked[0]['load'] == 0
    assert ranked[1]['load'] > 0


def test_past_work_wins_when_workload_is_equal(app, sample_data):
    proj, rep = sample_data['proj1'], sample_data['reporter']
    a = _add_dev('alpha', proj)
    b = _add_dev('bravo', proj)
    # Same workload for both (one major in progress each) ...
    _add_issue(proj, rep, 'CORE-20', 'Webhook signature verification fails for stripe events',
               'Stripe webhook HMAC signature check rejects valid payment events', assignee=a)
    _add_issue(proj, rep, 'CORE-21', 'Dark mode colours wrong on settings page',
               'Settings screen ignores the dark theme palette', assignee=b)
    sample_data['dev'].is_active = False  # take the fixture developer out of the comparison
    db.session.commit()

    issue = _add_issue(proj, rep, 'CORE-22', 'Stripe webhook events rejected',
                       'Valid stripe webhook payment events fail signature verification',
                       status=Issue.STATUS_REPORTED)
    ranked = AssignmentService.rank(issue)
    assert [r['user'].id for r in ranked] == [a.id, b.id]
    assert ranked[0]['method'] == 'ml'
    assert ranked[0]['expertise'] > ranked[1]['expertise']


def test_qa_waiting_work_counts_less_than_active_work(app, sample_data):
    dev = sample_data['dev']  # CORE-2: minor, assigned -> 2.0
    proj, rep = sample_data['proj1'], sample_data['reporter']
    _add_issue(proj, rep, 'CORE-30', 'Waiting on QA', assignee=dev,
               severity=Issue.SEV_CRITICAL, status=Issue.STATUS_QA_VERIFICATION)  # 5 * 0.3
    _add_issue(proj, rep, 'CORE-31', 'Done already', assignee=dev,
               severity=Issue.SEV_CRITICAL, status=Issue.STATUS_CLOSED)          # not counted
    load, open_count = AssignmentService.workload(dev.id)
    assert load == 3.5
    assert open_count == 2


def test_only_active_project_developers_are_candidates(app, sample_data):
    _add_dev('stranger')  # developer with no CORE membership
    ids = {u.id for u in AssignmentService.candidates(sample_data['proj1'].id)}
    assert ids == {sample_data['dev'].id}
    assert AssignmentService.candidates(sample_data['proj2'].id) == []  # SEC has no developers


def test_category_fallback_when_ml_disabled(app, sample_data):
    app.config['USE_ML'] = False
    proj, rep = sample_data['proj1'], sample_data['reporter']
    db_dev = _add_dev('dbexpert', proj)
    _add_issue(proj, rep, 'CORE-40', 'Old deadlock', assignee=db_dev, category='database',
               status=Issue.STATUS_RESOLVED)
    issue = _add_issue(proj, rep, 'CORE-41', 'New deadlock', category='database',
                       status=Issue.STATUS_REPORTED)
    ranked = AssignmentService.rank(issue)
    assert ranked[0]['user'].id == db_dev.id
    assert ranked[0]['method'] == 'category'


def test_no_developer_leaves_issue_unassigned(client, sample_data):
    login(client, 'admin@test.dev')
    client.post('/issues/new', data={
        'project_id': sample_data['proj2'].id, 'issue_type': 'bug', **OUTAGE,
    }, follow_redirects=True)
    created = Issue.query.filter_by(title=OUTAGE['title']).one()
    assert created.assignee_id is None
    assert created.status == Issue.STATUS_REPORTED


def test_auto_assign_can_be_switched_off(client, app, sample_data):
    app.config['AUTO_ASSIGN'] = False
    login(client, 'reporter@test.dev')
    client.post('/issues/new', data={
        'project_id': sample_data['proj1'].id, 'issue_type': 'bug', **OUTAGE,
    }, follow_redirects=True)
    created = Issue.query.filter_by(title=OUTAGE['title']).one()
    assert created.assignee_id is None
    assert created.status == Issue.STATUS_REPORTED
