from extensions import db
"""Role-based access control, project authorization, and admin safety tests."""

from models.user import User
from models.project import Project
from tests.conftest import login


def test_non_admin_blocked_from_admin_routes(client, sample_data):
    for email in ['reporter@test.dev', 'dev@test.dev']:
        login(client, email)
        for url in ['/admin/overview', '/admin/users', '/admin/projects', '/admin/analytics', '/admin/activity', '/admin/settings']:
            res = client.get(url)
            assert res.status_code == 403, f"{email} should be blocked from {url}"
        client.post('/auth/logout')


def test_project_level_idor_protection(client, sample_data):
    # Reporter belongs to CORE, NOT SEC
    login(client, 'reporter@test.dev')
    res = client.get('/issues/SEC-1')
    assert res.status_code == 403

    res_proj = client.get(f"/projects/{sample_data['proj2'].id}")
    assert res_proj.status_code == 403

    # Outsider belongs to NO projects
    client.post('/auth/logout')
    login(client, 'outsider@test.dev')
    assert client.get('/issues/CORE-1').status_code == 403
    assert client.get('/api/v1/issues/CORE-1').status_code == 403


def test_admin_can_manage_users_and_protect_last_admin(client, sample_data):
    login(client, 'admin@test.dev')
    admin_user = sample_data['admin']

    # Create a new user
    res = client.post('/admin/users/new', data={
        'first_name': 'Jane',
        'last_name': 'Doe',
        'username': 'janedoe',
        'email': 'jane@test.dev',
        'role': 'developer',
        'password': 'Password@123',
    }, follow_redirects=True)
    assert res.status_code == 200
    assert User.query.filter_by(email='jane@test.dev').first() is not None

    # Cannot deactivate self
    res_self = client.post(f'/admin/users/{admin_user.id}/toggle-active', follow_redirects=True)
    assert b'cannot deactivate your own account' in res_self.data
    assert db.session.get(User, admin_user.id).is_active is True

    # Cannot demote last active admin
    res_demote = client.post(f'/admin/users/{admin_user.id}/edit', data={
        'first_name': 'Admin',
        'last_name': 'User',
        'role': 'developer',
    }, follow_redirects=True)
    assert b'sole active administrator' in res_demote.data
    assert db.session.get(User, admin_user.id).role == User.ROLE_ADMIN


def test_admin_project_creation_and_archiving(client, sample_data):
    login(client, 'admin@test.dev')
    res = client.post('/admin/projects/new', data={
        'name': 'Billing Engine',
        'key': 'BILL',
        'description': 'Handles invoicing',
    }, follow_redirects=True)
    assert res.status_code == 200
    proj = Project.query.filter_by(key='BILL').first()
    assert proj is not None
    assert proj.status == Project.STATUS_ACTIVE

    res_arch = client.post(f'/admin/projects/{proj.id}/archive', follow_redirects=True)
    assert res_arch.status_code == 200
    assert db.session.get(Project, proj.id).status == Project.STATUS_ARCHIVED


def test_admin_assigns_project_membership_and_developer_appears_in_assignee_dropdown(client, sample_data):
    login(client, 'admin@test.dev')
    proj1 = sample_data['proj1']

    # Create a new developer with CORE project access
    res = client.post('/admin/users/new', data={
        'first_name': 'Lahari',
        'last_name': 'Bahari',
        'username': 'lahari_dev',
        'email': 'lahari@test.dev',
        'role': 'developer',
        'password': 'Password@123',
        'project_ids': [str(proj1.id)],
    }, follow_redirects=True)
    assert res.status_code == 200
    lahari = User.query.filter_by(email='lahari@test.dev').first()
    assert lahari is not None
    assert lahari.has_project_access(proj1.id)

    # Check Assignee dropdown on CORE-1 contains Lahari Bahari
    detail_res = client.get('/issues/CORE-1')
    assert detail_res.status_code == 200
    assert b'Lahari Bahari' in detail_res.data

    # Admin assigns CORE-1 to Lahari Bahari
    assign_res = client.post('/issues/CORE-1/assign', data={'assignee_id': lahari.id}, follow_redirects=True)
    assert assign_res.status_code == 200
    assert b'Lahari Bahari' in assign_res.data

    # Lahari logs in (by username) and is redirected to /developer/dashboard
    client.post('/auth/logout')
    login_res = login(client, 'lahari_dev', 'Password@123')
    assert login_res.status_code == 200
    assert b'Developer Workspace' in login_res.data
    assert b'CORE-1' in login_res.data

    # Dedicated /developer/dashboard route enforces developer/admin role
    dev_dash = client.get('/developer/dashboard?severity=critical')
    assert dev_dash.status_code == 200
    assert b'CORE-1' in dev_dash.data

    # /dashboard also stays accessible for developers
    dash = client.get('/dashboard')
    assert dash.status_code == 200
    assert b'Developer Workspace' in dash.data

    # Reporter is blocked (403) from /developer/dashboard and direct assign endpoint
    client.post('/auth/logout')
    login(client, 'reporter@test.dev')
    rep_dev_dash = client.get('/developer/dashboard')
    assert rep_dev_dash.status_code == 403
    assert client.post('/issues/CORE-1/assign', data={'assignee_id': lahari.id}).status_code == 403
