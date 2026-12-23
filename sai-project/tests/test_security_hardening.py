"""Enterprise security hardening tests for IntelliTrack.

Verifies:
1. HTTP Security Response Headers (strict nonce CSP with no unsafe-inline styles/scripts, HSTS).
2. Session Cookie Hardening (HttpOnly, SameSite=Lax, sliding 60-minute lifetime).
3. Attachment Download Security Headers, EXIF Metadata Stripping, Magic Bytes & ClamAV Hook.
4. Persistent Sliding-Window Rate Limiter (IP + Email brute-force defense, API limits).
5. Reverse Proxy IP Detection (ProxyFix X-Forwarded-For).
6. Protocol-Relative Open Redirect Prevention on `next` Parameter.
7. Password Strength, Single-Use Reset Tokens, Session Versioning (`logout-all`).
8. Mandatory Admin 2FA, SVG QR Code, Single-Use Backup Recovery Codes.
9. Email Verification on Signup & Suspicious Login Alerts.
10. Production SECRET_KEY Guard & ORM + DB-Trigger Audit Log Immutability.
"""

import io
import sqlite3
import pytest
import pyotp
from PIL import Image
from flask import g
from sqlalchemy import text
from app import create_app
from extensions import db
from models.user import User
from models.attachment import Attachment
from models.activity import Activity
from routes.auth import login_limiter, is_safe_redirect_url
from services.security_service import PersistentRateLimiter
from services.email_service import EmailService
from tests.conftest import login


def test_http_security_headers_present_on_all_responses(client):
    """Verify strict CSP (no unsafe-inline in script-src or style-src) and security headers."""
    res = client.get('/auth/login')
    assert res.status_code == 200

    assert res.headers.get('X-Content-Type-Options') == 'nosniff'
    assert res.headers.get('X-Frame-Options') == 'SAMEORIGIN'
    assert 'X-XSS-Protection' not in res.headers
    assert res.headers.get('Referrer-Policy') == 'strict-origin-when-cross-origin'
    assert res.headers.get('X-Download-Options') == 'noopen'

    csp = res.headers.get('Content-Security-Policy', '')
    assert "default-src 'self'" in csp
    assert "script-src 'self' 'nonce-" in csp
    assert "style-src 'self' 'nonce-" in csp
    assert "style-src-attr" not in csp
    assert "'unsafe-inline'" not in csp
    assert "object-src 'none'" in csp
    assert "form-action 'self'" in csp
    assert "frame-ancestors 'self'" in csp
    assert b'style="' not in res.data


def test_hsts_header_sent_when_enabled(app, client):
    """Verify Strict-Transport-Security header is emitted when HSTS_ENABLED is True."""
    app.config['HSTS_ENABLED'] = True
    res = client.get('/auth/login')
    assert 'max-age=31536000' in res.headers.get('Strict-Transport-Security', '')


def test_production_fails_with_weak_secret_key(monkeypatch):
    """Verify ProductionConfig refuses startup when SECRET_KEY is missing or default."""
    monkeypatch.setenv('SECRET_KEY', 'dev-secret-key-change-in-production')
    import importlib
    import config as config_mod
    importlib.reload(config_mod)
    with pytest.raises(RuntimeError, match='SECRET_KEY'):
        create_app('production')


def test_session_cookie_security_configuration(app):
    """Verify session cookie flags for XSS mitigation and CSRF resistance."""
    assert app.config['SESSION_COOKIE_HTTPONLY'] is True
    assert app.config['SESSION_COOKIE_SAMESITE'] == 'Lax'
    assert app.config['PERMANENT_SESSION_LIFETIME'].total_seconds() == 3600


def test_attachment_download_enforces_safe_headers(client, sample_data):
    """Verify that attachment downloads strictly enforce safe download headers."""
    login(client, 'reporter@test.dev')
    data = {
        'file': (io.BytesIO(b'timestamp=2026-11-23 level=INFO message=test_ok'), 'secure_audit.log')
    }
    upload_res = client.post('/issues/CORE-1/attachment', data=data, content_type='multipart/form-data', follow_redirects=True)
    assert upload_res.status_code == 200

    att = Attachment.query.filter_by(original_filename='secure_audit.log').first()
    assert att is not None

    res = client.get(f'/issues/CORE-1/attachments/{att.id}/download')
    assert res.status_code == 200
    assert 'attachment; filename=secure_audit.log' in res.headers.get('Content-Disposition', '')
    assert res.headers.get('X-Content-Type-Options') == 'nosniff'
    assert res.headers.get('X-Download-Options') == 'noopen'


def test_disguised_executable_upload_blocked_by_magic_bytes(client, sample_data):
    """Verify that an executable payload disguised as an image is rejected by magic byte inspection."""
    login(client, 'reporter@test.dev')
    fake_png_payload = b'MZ\x90\x00\x03\x00\x00\x00\x04\x00\x00\x00\xff\xff\x00\x00dangerous_payload'
    data = {'file': (io.BytesIO(fake_png_payload), 'malicious_imposter.png')}

    initial_count = Attachment.query.count()
    res = client.post('/issues/CORE-1/attachment', data=data, content_type='multipart/form-data', follow_redirects=True)
    assert res.status_code == 200
    assert b'Upload rejected' in res.data or b'disallowed binary' in res.data
    assert Attachment.query.count() == initial_count


def test_legitimate_png_magic_bytes_accepted_and_exif_stripped(client, app, sample_data):
    """Verify that a legitimate JPEG upload succeeds and EXIF metadata is stripped."""
    login(client, 'reporter@test.dev')

    buf = io.BytesIO()
    img = Image.new('RGB', (10, 10), color='red')
    exif = Image.Exif()
    exif[0x0131] = 'SecretCameraGPSMetadata'
    img.save(buf, format='JPEG', exif=exif)
    buf.seek(0)

    res = client.post(
        '/issues/CORE-1/attachment',
        data={'file': (buf, 'photo_with_exif.jpg')},
        content_type='multipart/form-data',
        follow_redirects=True,
    )
    assert res.status_code == 200
    att = Attachment.query.filter_by(original_filename='photo_with_exif.jpg').first()
    assert att is not None

    dl = client.get(f'/issues/CORE-1/attachments/{att.id}/download')
    assert dl.status_code == 200
    cleaned_img = Image.open(io.BytesIO(dl.data))
    assert len(cleaned_img.getexif()) == 0


def test_clamav_malware_block_when_enabled(client, sample_data, monkeypatch):
    """Verify uploads are rejected when ClamAV scanner flags a file."""
    login(client, 'reporter@test.dev')
    monkeypatch.setattr('routes.issues.scan_file_with_clamav', lambda path: (False, 'Malware scan failed: Eicar-Test-Signature FOUND'))

    initial_count = Attachment.query.count()
    res = client.post(
        '/issues/CORE-1/attachment',
        data={'file': (io.BytesIO(b'safe looking log text'), 'infected.log')},
        content_type='multipart/form-data',
        follow_redirects=True,
    )
    assert res.status_code == 200
    assert b'Malware scan failed' in res.data
    assert Attachment.query.count() == initial_count


def test_login_rate_limiter_blocks_brute_force_and_sends_alert(client, sample_data):
    """Verify 5+ failed login attempts trigger HTTP 429 and send a suspicious login alert."""
    test_ip = '198.51.100.42'
    login_limiter.reset(test_ip, email='admin@test.dev')
    EmailService.outbox.clear()

    for i in range(5):
        res = client.post(
            '/auth/login',
            data={'email': 'admin@test.dev', 'password': f'wrong_pass_{i}'},
            headers={'X-Test-Rate-Limit': '1'},
            environ_overrides={'REMOTE_ADDR': test_ip},
        )
        assert res.status_code == 200

    blocked_res = client.post(
        '/auth/login',
        data={'email': 'admin@test.dev', 'password': 'wrong_pass_6'},
        headers={'X-Test-Rate-Limit': '1'},
        environ_overrides={'REMOTE_ADDR': test_ip},
    )
    assert blocked_res.status_code == 429
    assert b'Too many login attempts' in blocked_res.data
    assert any('Suspicious login activity' in m['subject'] for m in EmailService.outbox)
    login_limiter.reset(test_ip, email='admin@test.dev')


def test_persistent_rate_limiter_blocks_rotating_ips_for_same_email(client):
    """Verify persistent DB-backed limiter catches rotating-IP attacks targeting one email."""
    target_email = 'target_victim@test.dev'
    for idx in range(5):
        ip = f'203.0.113.{10 + idx}'
        login_limiter.reset(ip, email=target_email if idx == 0 else None)
        res = client.post(
            '/auth/login',
            data={'email': target_email, 'password': 'WrongPassword!1'},
            headers={'X-Test-Rate-Limit': '1'},
            environ_overrides={'REMOTE_ADDR': ip},
        )
        assert res.status_code == 200

    fresh_limiter = PersistentRateLimiter()
    assert fresh_limiter.is_limited('203.0.113.99', email=target_email, max_attempts=5, window_seconds=60) is True
    login_limiter.reset('203.0.113.99', email=target_email)


def test_proxy_fix_reads_x_forwarded_for_ip(client):
    """Verify ProxyFix updates remote_addr from X-Forwarded-For instead of locking proxy IP."""
    forwarded_ip = '192.0.2.77'
    login_limiter.reset(forwarded_ip, email='proxy_victim@test.dev')
    for i in range(5):
        client.post(
            '/auth/login',
            data={'email': 'proxy_victim@test.dev', 'password': 'WrongPassword!1'},
            headers={'X-Test-Rate-Limit': '1', 'X-Forwarded-For': forwarded_ip},
            environ_overrides={'REMOTE_ADDR': '10.0.0.1'},
        )
    other_res = client.post(
        '/auth/login',
        data={'email': 'other_user@test.dev', 'password': 'WrongPassword!1'},
        headers={'X-Test-Rate-Limit': '1', 'X-Forwarded-For': '192.0.2.88'},
        environ_overrides={'REMOTE_ADDR': '10.0.0.1'},
    )
    assert other_res.status_code == 200
    login_limiter.reset(forwarded_ip, email='proxy_victim@test.dev')
    login_limiter.reset('192.0.2.88', email='other_user@test.dev')


def test_open_redirect_blocked_on_login_next_param(client, sample_data):
    """Verify protocol-relative (//evil.com) and external URLs in ?next= are rejected."""
    assert is_safe_redirect_url('/issues/CORE-1') is True
    assert is_safe_redirect_url('//evil.com/phish') is False
    assert is_safe_redirect_url('/\\evil.com') is False
    assert is_safe_redirect_url('https://evil.com') is False

    res = client.post(
        '/auth/login?next=//evil.com/phish',
        data={'email': 'reporter@test.dev', 'password': 'secret123'},
        follow_redirects=False,
    )
    assert res.status_code == 302
    assert 'evil.com' not in res.headers['Location']
    assert res.headers['Location'].endswith('/dashboard')


def test_api_rate_limiting_enforced(client, sample_data):
    """Verify /api/v1 endpoints enforce Flask-Limiter when rate limiting is active."""
    login(client, 'reporter@test.dev')
    for i in range(60):
        res = client.get('/api/v1/search?q=bug', headers={'X-Test-Rate-Limit': '1'})
        assert res.status_code == 200
    blocked = client.get('/api/v1/search?q=bug', headers={'X-Test-Rate-Limit': '1'})
    assert blocked.status_code == 429
    assert blocked.get_json()['success'] is False


def test_strong_password_policy_reset_and_session_invalidation(app, client, sample_data):
    """Verify password policy, single-use reset tokens, and global session invalidation."""
    weak_res = client.post('/auth/register', data={
        'username': 'weakuser',
        'email': 'weak@test.dev',
        'password': 'password123',
        'confirm_password': 'password123',
    }, follow_redirects=True)
    assert b'uppercase' in weak_res.data
    assert User.query.filter_by(email='weak@test.dev').first() is None

    # Create two separate browser clients logged in as reporter
    client_other = app.test_client()
    login(client, 'reporter@test.dev')
    login(client_other, 'reporter@test.dev')
    assert client_other.get('/dashboard').status_code == 200

    # Logout all devices from client 1 -> client 2's cookie becomes invalid immediately
    client.post('/auth/logout-all', follow_redirects=False)
    assert client_other.get('/dashboard', follow_redirects=False).status_code == 302

    # Password reset flow also invalidates prior sessions
    login(client_other, 'reporter@test.dev')
    g.pop('_login_user', None)  # Isolate simulated browser 1 from browser 2's shared test app_context
    EmailService.outbox.clear()
    client.post('/auth/forgot-password', data={'email': 'reporter@test.dev'}, follow_redirects=True)
    body = EmailService.outbox[-1]['body_text']
    token = body.split('/auth/reset-password/')[1].splitlines()[0].strip()

    reset_res = client.post(f'/auth/reset-password/{token}', data={
        'password': 'NewStrong@Password1',
        'confirm_password': 'NewStrong@Password1',
    }, follow_redirects=True)
    assert b'signed out' in reset_res.data
    g.pop('_login_user', None)
    assert client_other.get('/dashboard', follow_redirects=False).status_code == 302

    # Old token cannot be reused
    reuse_res = client.get(f'/auth/reset-password/{token}', follow_redirects=True)
    assert b'invalid or has expired' in reuse_res.data


def test_mandatory_admin_2fa_qr_and_backup_recovery_codes(app, client, sample_data):
    """Verify mandatory admin 2FA enrollment, SVG QR rendering, and single-use backup codes."""
    app.config['ENFORCE_ADMIN_2FA'] = True

    # Admin without 2FA is forced to /auth/2fa/setup and blocked from /admin/overview
    res = client.post('/auth/login', data={'email': 'admin@test.dev', 'password': 'secret123'}, follow_redirects=False)
    assert res.status_code == 302
    assert '/auth/2fa/setup' in res.headers['Location']
    assert '/auth/2fa/setup' in client.get('/admin/overview', follow_redirects=False).headers['Location']

    setup_page = client.get('/auth/2fa/setup')
    assert setup_page.status_code == 200
    assert b'data:image/svg+xml;base64,' in setup_page.data

    admin = User.query.filter_by(email='admin@test.dev').first()
    valid_code = pyotp.TOTP(admin.totp_secret).now()
    enable_res = client.post('/auth/2fa/setup', data={'code': valid_code}, follow_redirects=True)
    assert b'Save your backup recovery codes now' in enable_res.data

    # Extract one backup code from rendered HTML
    import re
    codes = re.findall(r'code-pill">([A-Z0-9]{4}-[A-Z0-9]{4})</code>', enable_res.data.decode('utf-8'))
    assert len(codes) == 8

    # Admin cannot disable 2FA while ENFORCE_ADMIN_2FA is active
    disable_res = client.post('/auth/2fa/disable', data={'password': 'secret123', 'code': pyotp.TOTP(admin.totp_secret).now()}, follow_redirects=True)
    assert b'cannot disable 2FA' in disable_res.data
    assert db.session.get(User, admin.id).totp_enabled is True

    client.post('/auth/logout')

    # Sign in using a single-use backup recovery code
    pw_res = client.post('/auth/login', data={'email': 'admin@test.dev', 'password': 'secret123'}, follow_redirects=False)
    assert '/auth/2fa/verify' in pw_res.headers['Location']

    backup_login = client.post('/auth/2fa/verify', data={'code': codes[0]}, follow_redirects=True)
    assert b'System Overview' in backup_login.data

    # Same backup code cannot be reused
    client.post('/auth/logout')
    client.post('/auth/login', data={'email': 'admin@test.dev', 'password': 'secret123'})
    reuse_backup = client.post('/auth/2fa/verify', data={'code': codes[0]}, follow_redirects=True)
    assert b'Invalid authenticator or backup code' in reuse_backup.data


def test_email_verification_required_on_signup_when_enabled(app, client, sample_data):
    """Verify unverified accounts cannot log in until clicking verification token."""
    app.config['REQUIRE_EMAIL_VERIFICATION'] = True
    EmailService.outbox.clear()

    client.post('/auth/register', data={
        'username': 'verifyme',
        'email': 'verifyme@test.dev',
        'password': 'Password@123',
        'confirm_password': 'Password@123',
    }, follow_redirects=True)

    user = User.query.filter_by(email='verifyme@test.dev').first()
    assert user is not None
    assert user.email_verified is False

    # Unverified login blocked
    blocked = login(client, 'verifyme@test.dev', 'Password@123')
    assert b'verify your email' in blocked.data

    # Verify via token from EmailService.outbox
    body = EmailService.outbox[-1]['body_text']
    token = body.split('/auth/verify-email/')[1].splitlines()[0].strip()
    verified = client.get(f'/auth/verify-email/{token}', follow_redirects=True)
    assert b'email is verified' in verified.data
    assert User.query.filter_by(email='verifyme@test.dev').first().email_verified is True

    ok = login(client, 'verifyme@test.dev', 'Password@123')
    assert b'Reporter Dashboard' in ok.data


def test_audit_log_is_append_only_at_orm_and_db_trigger_level(app, client, sample_data):
    """Verify Activity records cannot be mutated/deleted via ORM or raw SQL triggers."""
    from app import ensure_audit_triggers
    ensure_audit_triggers()

    act = Activity(actor_id=sample_data['admin'].id, event_type=Activity.EVT_SECURITY_EVENT, details='Immutable test event')
    db.session.add(act)
    db.session.commit()

    # 1. ORM guard
    act.details = 'Tampered details'
    with pytest.raises(ValueError, match='append-only'):
        db.session.commit()
    db.session.rollback()

    db.session.delete(act)
    with pytest.raises(ValueError, match='append-only'):
        db.session.commit()
    db.session.rollback()

    # 2. DB trigger guard (raw SQL)
    with pytest.raises(Exception, match='append-only'):
        db.session.execute(text("UPDATE activities SET details = 'sql tampered' WHERE id = :id"), {'id': act.id})
    db.session.rollback()

    with pytest.raises(Exception, match='append-only'):
        db.session.execute(text("DELETE FROM activities WHERE id = :id"), {'id': act.id})
    db.session.rollback()

    login(client, 'admin@test.dev')
    export_res = client.get('/admin/activity/export')
    assert export_res.status_code == 200
    assert export_res.mimetype == 'application/x-ndjson'
    assert b'Immutable test event' in export_res.data


def test_2fa_setup_page_says_why_admin_pages_are_locked(app, client, sample_data):
    """A blocked admin lands on 2FA setup; the page must say why."""
    notice = b'Admin pages are locked until you enable two-factor authentication.'
    client.post('/auth/login', data={'email': 'admin@test.dev', 'password': 'secret123'})

    app.config['ENFORCE_ADMIN_2FA'] = False
    assert notice not in client.get('/auth/2fa/setup').data

    app.config['ENFORCE_ADMIN_2FA'] = True
    assert notice in client.get('/auth/2fa/setup').data


def test_totp_secret_encrypted_at_rest_and_legacy_compatible(app, sample_data):
    """TOTP secrets must be Fernet-encrypted in the DB while still reading legacy plaintext."""
    admin = sample_data['admin']
    secret = admin.generate_totp_secret()
    db.session.commit()

    raw_val = db.session.execute(
        text("SELECT totp_secret FROM users WHERE id = :id"),
        {'id': admin.id},
    ).scalar()
    assert raw_val.startswith('enc:')
    assert secret not in raw_val

    db.session.expire(admin)
    assert admin.totp_secret == secret
    assert admin.verify_totp(pyotp.TOTP(secret).now()) is True

    # Legacy plaintext row compatibility
    legacy_secret = pyotp.random_base32()
    db.session.execute(
        text("UPDATE users SET totp_secret = :s WHERE id = :id"),
        {'s': legacy_secret, 'id': admin.id},
    )
    db.session.commit()
    db.session.expire(admin)
    assert admin.totp_secret == legacy_secret
    assert admin.verify_totp(pyotp.TOTP(legacy_secret).now()) is True
