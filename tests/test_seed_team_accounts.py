"""seed-db leaves exactly one account per team member, even on the shipped database."""

from extensions import db
from models.activity import Activity
from models.issue import Issue
from models.project import Project, ProjectMembership
from models.user import User
from seed import seed_database

TEAM = {
    'saisanath@intellitrack.dev': ('Saisanath', User.ROLE_REPORTER),
    'hanvith.admin@intellitrack.dev': ('Hanvith Varma', User.ROLE_ADMIN),
    'hanvith@intellitrack.dev': ('Hanvith Varma', User.ROLE_DEVELOPER),
    'aathilakshmi@intellitrack.dev': ('Aathi Laxmi', User.ROLE_DEVELOPER),
    'deepanshu@intellitrack.dev': ('Deepanshu Upadhyay', User.ROLE_DEVELOPER),
    'lahari@intellitrack.dev': ('Lahari Bhairi', User.ROLE_REPORTER),
}


def _user(username, email, first, last, role):
    u = User(username=username, email=email, password_hash='x', first_name=first,
             last_name=last, role=role, is_active=True)
    db.session.add(u)
    db.session.flush()
    return u


def _check_team(app):
    users = [u for u in User.query.all() if not u.is_deleted]
    assert sorted(u.email for u in users) == sorted(TEAM)
    for u in users:
        name, role = TEAM[u.email]
        assert f'{u.first_name} {u.last_name}'.strip() == name
        assert u.role == role
    for issue in Issue.query.filter(Issue.assignee_id.isnot(None)):
        assert issue.assignee.role == User.ROLE_DEVELOPER


def test_seed_merges_shipped_demo_accounts_into_team_accounts(app):
    """The shipped database's own accounts (admin@, akash@, laxmiji@, lahari@...user)."""
    with app.app_context():
        proj = Project(name='E-Commerce Platform', key='ECOM', description='', status=Project.STATUS_ACTIVE)
        db.session.add(proj)
        db.session.flush()
        deepanshu_admin = _user('admin', 'admin@intellitrack.dev', 'Deepanshu', 'Upadhyay', User.ROLE_ADMIN)
        akash = _user('dev_akash', 'akash@intellitrack.dev', 'Akash', 'Kumar', User.ROLE_DEVELOPER)
        _user('dev_laxmiJi', 'laxmiji@intellitrack.dev', 'Aathi', 'Laxmi', User.ROLE_DEVELOPER)
        _user('reporter_hanvith', 'hanvith@intellitrack.dev', 'Hanvith', '', User.ROLE_REPORTER)
        _user('lahari_user', 'lahari@intellitrack.user', 'Lahari', 'Bhairi', User.ROLE_DEVELOPER)
        db.session.add(ProjectMembership(user_id=akash.id, project_id=proj.id, role='member'))
        issue = Issue(project_id=proj.id, issue_key='ECOM-1', title='t', description='d',
                      reporter_id=deepanshu_admin.id, assignee_id=akash.id)
        db.session.add(issue)
        db.session.commit()

        from seed import seed_database
        seed_database(force_reset=True)
        seed_database()

        _check_team(app)
        issue = Issue.query.filter_by(issue_key='ECOM-1').first()
        assert issue.reporter.email == 'deepanshu@intellitrack.dev'


def test_seed_merges_duplicates_when_both_accounts_exist(app):
    """A database that was already seeded once with the old seed (10 accounts)."""
    with app.app_context():
        from seed import seed_database
        seed_database()
        proj = Project.query.filter_by(key='ECOM').first()
        akash = _user('dev_akash', 'akash@intellitrack.dev', 'Akash', 'Kumar', User.ROLE_DEVELOPER)
        laxmi = _user('dev_laxmiJi', 'laxmiji@intellitrack.dev', 'Aathi', 'Laxmi', User.ROLE_DEVELOPER)
        _user('lahari_user', 'lahari@intellitrack.user', 'Lahari', 'Bhairi', User.ROLE_DEVELOPER)
        _user('admin', 'admin@intellitrack.dev', 'Deepanshu', 'Upadhyay', User.ROLE_ADMIN)
        db.session.add(ProjectMembership(user_id=akash.id, project_id=proj.id, role='member'))
        some_issue = Issue.query.order_by(Issue.id).first()
        some_issue.assignee_id = akash.id
        db.session.add(Activity(issue_id=some_issue.id, actor_id=laxmi.id, event_type='commented'))
        db.session.commit()
        issue_count = Issue.query.count()

        seed_database(force_reset=True)

        _check_team(app)
        assert Issue.query.count() == issue_count
        # History stays on the retired account, shown under the person's team name.
        entry = Activity.query.filter_by(event_type='commented').one()
        assert entry.actor.is_deleted and entry.actor.first_name == 'Aathi'
        lahari = User.query.filter_by(email='lahari@intellitrack.dev').first()
        assert ProjectMembership.query.filter_by(user_id=lahari.id, project_id=proj.id).count() == 1


def test_seed_does_not_overwrite_existing_users(app):
    """Running seed_database() again must preserve custom passwords, names, roles, and active flags."""
    with app.app_context():
        from seed import seed_database
        seed_database()

        dev = User.query.filter_by(email='deepanshu@intellitrack.dev').first()
        dev.password_hash = 'custom-user-hash'
        dev.first_name = 'CustomFirst'
        dev.is_active = False
        db.session.commit()

        seed_database()

        refreshed = User.query.filter_by(email='deepanshu@intellitrack.dev').first()
        assert refreshed.password_hash == 'custom-user-hash'
        assert refreshed.first_name == 'CustomFirst'
        assert refreshed.is_active is False


def test_seed_keeps_a_team_account_whose_email_was_changed(app):
    """A developer who moved to a real address is found by username; seeding neither crashes nor undoes it."""
    with app.app_context():
        from seed import seed_database
        seed_database()
        dev = User.query.filter_by(username='hanvith').first()
        dev.email = 'real.person@example.com'
        db.session.commit()

        seed_database()
        seed_database(force_reset=True)

        assert User.query.filter_by(username='hanvith').count() == 1
        assert User.query.filter_by(username='hanvith').first().email == 'real.person@example.com'
        assert User.query.filter_by(email='hanvith@intellitrack.dev').count() == 0


def test_seed_retires_the_old_aakash_account(app):
    """Aakash is not on the team: an existing account is retired and its tickets move to Lahari."""
    with app.app_context():
        aakash = _user('aakash', 'aakash@intellitrack.dev', 'Aakash', '', User.ROLE_REPORTER)
        _user('lahari', 'lahari@intellitrack.dev', 'Lahari', 'Bhairi', User.ROLE_REPORTER)
        proj = Project(name='P', key='PRJ', description='', status=Project.STATUS_ACTIVE)
        db.session.add(proj)
        db.session.flush()
        db.session.add(Issue(project_id=proj.id, issue_key='PRJ-1', title='t', description='d',
                             reporter_id=aakash.id))
        db.session.commit()

        seed_database()

        _check_team(app)
        lahari = User.query.filter_by(email='lahari@intellitrack.dev').first()
        assert Issue.query.filter_by(title='t').one().reporter_id == lahari.id
        assert db.session.get(User, aakash.id).is_deleted
