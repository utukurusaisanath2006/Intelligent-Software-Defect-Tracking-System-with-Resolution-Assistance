"""User profile viewing, editing, validation, and password change tests."""

from models.user import User
from tests.conftest import login


def test_profile_requires_login(client):
    res = client.get('/profile/', follow_redirects=False)
    assert res.status_code == 302
    assert '/auth/login' in res.headers['Location']


def test_view_and_update_profile_details(client, sample_data):
    login(client, 'dev@test.dev')

    res = client.get('/profile/')
    assert res.status_code == 200
    assert b'Account &amp; Profile' in res.data
    assert b'Dev Engineer' in res.data
    assert b'href="/profile/" class="sidebar-user"' in res.data
    assert b'href="/profile/" class="topbar-user-btn"' in res.data

    update_res = client.post('/profile/', data={
        'first_name': 'Akash',
        'last_name': 'Kumar',
        'username': 'dev_akash_updated',
        'email': 'akash.updated@test.dev',
        'gender': 'male',
        'phone': '+91 9876500000',
        'job_title': 'Backend Developer',
        'department': 'Core Platform',
        'location': 'Hyderabad, IST',
        'bio': 'Focusing on API reliability and defect resolution.',
        'role': 'admin',  # Attempted role escalation must be ignored
    }, follow_redirects=True)

    assert update_res.status_code == 200
    assert b'Profile details updated successfully' in update_res.data
    assert b'Akash Kumar' in update_res.data
    assert b'Backend Developer' in update_res.data

    user = User.query.filter_by(email='akash.updated@test.dev').first()
    assert user is not None
    assert user.username == 'dev_akash_updated'
    assert user.gender == 'male'
    assert user.job_title == 'Backend Developer'
    assert user.department == 'Core Platform'
    assert user.location == 'Hyderabad, IST'
    assert user.role == User.ROLE_DEVELOPER  # Role was NOT escalated


def test_profile_rejects_duplicate_username_or_email(client, sample_data):
    login(client, 'dev@test.dev')

    res_dup_email = client.post('/profile/', data={
        'first_name': 'Dev',
        'last_name': 'Engineer',
        'username': 'dev_t',
        'email': 'admin@test.dev',
    }, follow_redirects=True)
    assert b'already registered to another user' in res_dup_email.data

    res_dup_un = client.post('/profile/', data={
        'first_name': 'Dev',
        'last_name': 'Engineer',
        'username': 'admin_t',
        'email': 'dev@test.dev',
    }, follow_redirects=True)
    assert b'already taken by another user' in res_dup_un.data


def test_profile_change_password_validation_and_success(client, sample_data):
    login(client, 'reporter@test.dev')

    # Wrong current password
    bad_cur = client.post('/profile/password', data={
        'current_password': 'wrongpassword',
        'new_password': 'newpassword123',
        'confirm_password': 'newpassword123',
    }, follow_redirects=True)
    assert b'Current password is incorrect' in bad_cur.data

    # Mismatched confirmation
    mismatch = client.post('/profile/password', data={
        'current_password': 'secret123',
        'new_password': 'newpassword123',
        'confirm_password': 'differentpassword',
    }, follow_redirects=True)
    assert b'do not match' in mismatch.data

    # Valid password change
    ok = client.post('/profile/password', data={
        'current_password': 'secret123',
        'new_password': 'newpassword123',
        'confirm_password': 'newpassword123',
    }, follow_redirects=True)
    assert b'Your password has been updated successfully' in ok.data

    # Re-login with new password
    client.post('/auth/logout')
    relogin = login(client, 'reporter@test.dev', 'newpassword123')
    assert relogin.status_code == 200
    assert b'Reporter Dashboard' in relogin.data
