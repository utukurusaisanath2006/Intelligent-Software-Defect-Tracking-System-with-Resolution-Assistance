"""Authentication routes: login, registration, logout, password reset, email verify, and TOTP 2FA."""

from urllib.parse import urlsplit
from flask import Blueprint, render_template, redirect, url_for, flash, request, current_app, session
from flask_login import login_user, logout_user, current_user, login_required
from models.user import User
from models.activity import Activity
from extensions import db
from services.security_service import PersistentRateLimiter, validate_password_strength
from services.email_service import EmailService

auth_bp = Blueprint('auth', __name__)

login_limiter = PersistentRateLimiter()
register_limiter = PersistentRateLimiter()
reset_limiter = PersistentRateLimiter()


def is_safe_redirect_url(target):
    """Allow only local relative paths, blocking protocol-relative (//evil.com) and external URLs."""
    if not target or not isinstance(target, str):
        return False
    if not target.startswith('/') or target.startswith('//') or target.startswith('/\\'):
        return False
    parts = urlsplit(target)
    return parts.scheme == '' and parts.netloc == ''


def _should_rate_limit():
    """Apply rate limits in production/dev, and in tests when X-Test-Rate-Limit header is set."""
    return not (current_app.config.get('TESTING', False) and not request.headers.get('X-Test-Rate-Limit'))


def _complete_login(user, remember=False, next_page=None, client_ip='127.0.0.1'):
    """Finalize Flask-Login session creation and redirect user to their workspace."""
    login_user(user, remember=remember)
    current_app.logger.info(f"User '{user.username}' successfully authenticated from ip={client_ip}")

    if user.is_admin and current_app.config.get('ENFORCE_ADMIN_2FA', True) and not user.totp_enabled:
        flash('Administrators must enable Two-Factor Authentication before accessing the workspace.', 'info')
        return redirect(url_for('auth.setup_2fa'))

    if is_safe_redirect_url(next_page):
        return redirect(next_page)

    if user.is_admin:
        return redirect(url_for('admin.overview'))
    if user.is_developer:
        return redirect(url_for('developer.dashboard'))
    return redirect(url_for('dashboard.index'))


@auth_bp.route('/login', methods=['GET', 'POST'])
def login():
    """User login page."""
    if current_user.is_authenticated:
        if current_user.is_admin:
            if current_app.config.get('ENFORCE_ADMIN_2FA', True) and not current_user.totp_enabled:
                return redirect(url_for('auth.setup_2fa'))
            return redirect(url_for('admin.overview'))
        if current_user.is_developer:
            return redirect(url_for('developer.dashboard'))
        return redirect(url_for('dashboard.index'))

    if request.method == 'POST':
        client_ip = request.remote_addr or '127.0.0.1'
        identifier = request.form.get('email', '').strip()
        email = identifier.lower()
        password = request.form.get('password', '')
        remember = bool(request.form.get('remember'))

        if _should_rate_limit() and login_limiter.is_limited(client_ip, email=email, max_attempts=5, window_seconds=60):
            current_app.logger.warning(f"Security Alert: Rate limit exceeded on /auth/login from ip={client_ip} email={email}")
            target_user = User.query.filter(
                (User.email == email) | (User.username == identifier)
            ).first()
            if target_user:
                EmailService.send_security_alert(
                    target_user,
                    'Suspicious login activity: 5+ failed login attempts blocked',
                    client_ip=client_ip,
                    throttle=True,
                )
                db.session.add(Activity(
                    actor_id=target_user.id,
                    event_type=Activity.EVT_SECURITY_EVENT,
                    details=f"Suspicious login attempts blocked (429) from ip={client_ip}",
                ))
                db.session.commit()
            flash('Too many login attempts. Please wait 1 minute before trying again.', 'error')
            return render_template('auth/login.html'), 429

        if not identifier or not password:
            flash('Please provide both email/username and password.', 'error')
            return render_template('auth/login.html')

        user = User.query.filter(
            (User.email == identifier.lower()) | (User.username == identifier)
        ).first()

        if user and user.check_password(password):
            if not user.is_active:
                current_app.logger.warning(f"Security Alert: Deactivated user '{identifier}' attempted login from ip={client_ip}")
                flash('Your account has been deactivated. Please contact an administrator.', 'error')
                return render_template('auth/login.html')

            if current_app.config.get('REQUIRE_EMAIL_VERIFICATION', True) and not user.email_verified:
                flash('Please verify your email address before signing in.', 'error')
                return render_template('auth/login.html', unverified_email=user.email)

            next_page = request.args.get('next')

            if user.totp_enabled and user.totp_secret:
                session['pending_2fa_user_id'] = user.id
                session['pending_2fa_remember'] = remember
                session['pending_2fa_next'] = next_page if is_safe_redirect_url(next_page) else ''
                return redirect(url_for('auth.verify_2fa'))

            login_limiter.reset(client_ip, email=email)
            return _complete_login(user, remember=remember, next_page=next_page, client_ip=client_ip)
        else:
            current_app.logger.warning(f"Security Alert: Failed login attempt for identifier='{identifier}' from ip={client_ip}")
            flash('Invalid email address or password.', 'error')

    return render_template('auth/login.html')


@auth_bp.route('/register', methods=['GET', 'POST'])
def register():
    """User registration page."""
    if current_user.is_authenticated:
        return redirect(url_for('dashboard.index'))

    if request.method == 'POST':
        client_ip = request.remote_addr or '127.0.0.1'
        username = request.form.get('username', '').strip()
        email = request.form.get('email', '').strip().lower()
        first_name = request.form.get('first_name', '').strip()
        last_name = request.form.get('last_name', '').strip()
        password = request.form.get('password', '')
        confirm_password = request.form.get('confirm_password', '')

        if _should_rate_limit() and register_limiter.is_limited(client_ip, email=email, max_attempts=10, window_seconds=60):
            current_app.logger.warning(f"Security Alert: Rate limit exceeded on /auth/register from ip={client_ip}")
            flash('Too many registration attempts. Please wait 1 minute before trying again.', 'error')
            return render_template('auth/register.html'), 429

        if not username or not email or not password:
            flash('Username, email, and password are required.', 'error')
            return render_template('auth/register.html')

        if password != confirm_password:
            flash('Passwords do not match.', 'error')
            return render_template('auth/register.html')

        is_strong, strength_err = validate_password_strength(password)
        if not is_strong:
            flash(strength_err, 'error')
            return render_template('auth/register.html')

        if User.query.filter_by(email=email).first():
            flash('An account with this email address already exists.', 'error')
            return render_template('auth/register.html')

        if User.query.filter_by(username=username).first():
            flash('This username is already taken.', 'error')
            return render_template('auth/register.html')

        require_verify = bool(current_app.config.get('REQUIRE_EMAIL_VERIFICATION', True))
        user = User(
            username=username,
            email=email,
            first_name=first_name,
            last_name=last_name,
            role=User.ROLE_REPORTER,
            is_active=True,
            email_verified=not require_verify,
        )
        user.set_password(password)
        db.session.add(user)
        db.session.commit()

        if require_verify:
            token = user.get_email_verification_token()
            verify_url = url_for('auth.verify_email', token=token, _external=True)
            EmailService.send_email(
                to_email=user.email,
                subject='[IntelliTrack] Verify Your Email Address',
                body_text=(
                    f"Hello {user.full_name},\n\n"
                    f"Please verify your email address to activate your IntelliTrack account:\n"
                    f"{verify_url}\n\n"
                    f"This link expires in 24 hours.\n"
                ),
            )
            flash('Account registered! Please verify your email using the link sent to you before signing in.', 'success')
        else:
            flash('Your account has been registered. Please log in.', 'success')
        return redirect(url_for('auth.login'))

    return render_template('auth/register.html')


@auth_bp.route('/verify-email/<token>')
def verify_email(token):
    """Verify user email address using a signed time-limited token."""
    user = User.verify_email_token(token)
    if not user:
        flash('This email verification link is invalid or has expired.', 'error')
        return redirect(url_for('auth.login'))

    if not user.email_verified:
        user.email_verified = True
        db.session.add(Activity(
            actor_id=user.id,
            event_type=Activity.EVT_SECURITY_EVENT,
            details=f"Email verified for user {user.username}",
        ))
        db.session.commit()
    flash('Your email is verified! You can now sign in.', 'success')
    return redirect(url_for('auth.login'))


@auth_bp.route('/resend-verification', methods=['POST'])
def resend_verification():
    """Resend email verification link for an unverified account."""
    client_ip = request.remote_addr or '127.0.0.1'
    email = request.form.get('email', '').strip().lower()
    if _should_rate_limit() and reset_limiter.is_limited(client_ip, email=email, max_attempts=5, window_seconds=60):
        flash('Too many requests. Please wait 1 minute before trying again.', 'error')
        return redirect(url_for('auth.login'))

    if email:
        user = User.query.filter_by(email=email, is_active=True).first()
        if user and not user.email_verified:
            token = user.get_email_verification_token()
            verify_url = url_for('auth.verify_email', token=token, _external=True)
            EmailService.send_email(
                to_email=user.email,
                subject='[IntelliTrack] Verify Your Email Address',
                body_text=(
                    f"Hello {user.full_name},\n\n"
                    f"Verify your IntelliTrack email address:\n{verify_url}\n"
                ),
            )
    flash('If an unverified account matches that email, a verification link has been sent.', 'info')
    return redirect(url_for('auth.login'))


@auth_bp.route('/forgot-password', methods=['GET', 'POST'])
def forgot_password():
    """Request a time-limited password reset link."""
    if current_user.is_authenticated:
        return redirect(url_for('dashboard.index'))

    if request.method == 'POST':
        client_ip = request.remote_addr or '127.0.0.1'
        email = request.form.get('email', '').strip().lower()

        if _should_rate_limit() and reset_limiter.is_limited(client_ip, email=email, max_attempts=5, window_seconds=60):
            current_app.logger.warning(f"Security Alert: Rate limit exceeded on /auth/forgot-password from ip={client_ip}")
            flash('Too many reset requests. Please wait 1 minute before trying again.', 'error')
            return render_template('auth/forgot_password.html'), 429

        if email:
            user = User.query.filter_by(email=email, is_active=True).first()
            if user:
                token = user.get_reset_token()
                reset_url = url_for('auth.reset_password', token=token, _external=True)
                EmailService.send_email(
                    to_email=user.email,
                    subject='[IntelliTrack] Password Reset Request',
                    body_text=(
                        f"Hello {user.full_name},\n\n"
                        f"Use the link below to reset your IntelliTrack password (valid for 30 minutes):\n"
                        f"{reset_url}\n\n"
                        f"If you did not request this, you can safely ignore this message.\n"
                    ),
                )
        flash('If an active account matches that email, a password reset link has been sent.', 'info')
        return redirect(url_for('auth.login'))

    return render_template('auth/forgot_password.html')


@auth_bp.route('/reset-password/<token>', methods=['GET', 'POST'])
def reset_password(token):
    """Reset password using a signed, time-limited token and invalidate all active sessions."""
    if current_user.is_authenticated:
        return redirect(url_for('dashboard.index'))

    user = User.verify_reset_token(token)
    if not user:
        flash('This password reset link is invalid or has expired.', 'error')
        return redirect(url_for('auth.forgot_password'))

    if request.method == 'POST':
        client_ip = request.remote_addr or '127.0.0.1'
        if _should_rate_limit() and reset_limiter.is_limited(client_ip, email=user.email, max_attempts=5, window_seconds=60):
            flash('Too many attempts. Please wait 1 minute before trying again.', 'error')
            return render_template('auth/reset_password.html', token=token), 429

        password = request.form.get('password', '')
        confirm_password = request.form.get('confirm_password', '')
        if password != confirm_password:
            flash('Passwords do not match.', 'error')
            return render_template('auth/reset_password.html', token=token)

        is_strong, strength_err = validate_password_strength(password)
        if not is_strong:
            flash(strength_err, 'error')
            return render_template('auth/reset_password.html', token=token)

        user.set_password(password)
        user.invalidate_sessions()
        db.session.add(Activity(
            actor_id=user.id,
            event_type=Activity.EVT_PASSWORD_RESET,
            details=f"Password reset completed and active sessions invalidated from ip={client_ip}",
        ))
        db.session.commit()
        login_limiter.reset(client_ip, email=user.email)
        EmailService.send_security_alert(user, 'Your password was reset and active sessions were signed out', client_ip=client_ip)
        flash('Your password has been updated and all prior sessions were signed out.', 'success')
        return redirect(url_for('auth.login'))

    return render_template('auth/reset_password.html', token=token)


@auth_bp.route('/logout-all', methods=['POST'])
@login_required
def logout_all():
    """Invalidate every active session cookie for the current user across all devices."""
    client_ip = request.remote_addr or '127.0.0.1'
    current_user.invalidate_sessions()
    db.session.add(Activity(
        actor_id=current_user.id,
        event_type=Activity.EVT_SECURITY_EVENT,
        details=f"All active sessions invalidated by user {current_user.username} from ip={client_ip}",
    ))
    db.session.commit()
    logout_user()
    flash('You have been signed out from all devices.', 'info')
    return redirect(url_for('auth.login'))


@auth_bp.route('/2fa/verify', methods=['GET', 'POST'])
def verify_2fa():
    """Verify TOTP authenticator code or single-use backup recovery code to complete login."""
    pending_id = session.get('pending_2fa_user_id')
    if not pending_id:
        return redirect(url_for('auth.login'))

    user = db.session.get(User, pending_id)
    if not user or not user.is_active or not user.totp_enabled:
        session.pop('pending_2fa_user_id', None)
        return redirect(url_for('auth.login'))

    if request.method == 'POST':
        client_ip = request.remote_addr or '127.0.0.1'
        if _should_rate_limit() and login_limiter.is_limited(client_ip, email=user.email, max_attempts=5, window_seconds=60):
            EmailService.send_security_alert(user, '5+ failed 2FA attempts blocked', client_ip=client_ip, throttle=True)
            flash('Too many 2FA attempts. Please wait 1 minute before trying again.', 'error')
            return render_template('auth/verify_2fa.html'), 429

        code = request.form.get('code', '').strip()
        used_backup = False
        valid = user.verify_totp(code)
        if not valid:
            valid = user.consume_backup_code(code)
            used_backup = valid

        if valid:
            if used_backup:
                db.session.add(Activity(
                    actor_id=user.id,
                    event_type=Activity.EVT_2FA_UPDATED,
                    details=f"Backup recovery code used for login from ip={client_ip} ({user.remaining_backup_codes_count()} left)",
                ))
                db.session.commit()
                EmailService.send_security_alert(user, 'A 2FA backup recovery code was used to sign in', client_ip=client_ip)

            remember = bool(session.pop('pending_2fa_remember', False))
            next_page = session.pop('pending_2fa_next', '')
            session.pop('pending_2fa_user_id', None)
            login_limiter.reset(client_ip, email=user.email)
            return _complete_login(user, remember=remember, next_page=next_page, client_ip=client_ip)

        current_app.logger.warning(f"Security Alert: Invalid 2FA code for user='{user.username}' from ip={client_ip}")
        flash('Invalid authenticator or backup code. Please try again.', 'error')

    return render_template('auth/verify_2fa.html')


@auth_bp.route('/2fa/setup', methods=['GET', 'POST'])
@login_required
def setup_2fa():
    """Configure or enable TOTP Two-Factor Authentication with SVG QR code & backup codes."""
    if not current_user.totp_secret:
        current_user.generate_totp_secret()
        db.session.commit()

    if request.method == 'POST':
        code = request.form.get('code', '').strip()
        if current_user.verify_totp(code):
            current_user.totp_enabled = True
            backup_codes = current_user.generate_backup_codes()
            db.session.add(Activity(
                actor_id=current_user.id,
                event_type=Activity.EVT_2FA_UPDATED,
                details=f"TOTP 2FA enabled for user {current_user.username}",
            ))
            db.session.commit()
            EmailService.send_security_alert(
                current_user,
                'Two-Factor Authentication (2FA) was enabled on your account',
                client_ip=request.remote_addr or '127.0.0.1',
            )
            flash('Two-Factor Authentication (2FA) is now enabled. Save your backup codes below!', 'success')
            return render_template(
                'auth/setup_2fa.html',
                totp_secret=current_user.totp_secret,
                totp_uri=current_user.get_totp_uri(),
                qr_data_uri=current_user.get_totp_qr_data_uri(),
                new_backup_codes=backup_codes,
                remaining_backup_count=current_user.remaining_backup_codes_count(),
                admin_2fa_enforced=bool(current_user.is_admin and current_app.config.get('ENFORCE_ADMIN_2FA', True)),
            )
        flash('Verification failed: invalid 6-digit authenticator code.', 'error')

    return render_template(
        'auth/setup_2fa.html',
        totp_secret=current_user.totp_secret,
        totp_uri=current_user.get_totp_uri(),
        qr_data_uri=current_user.get_totp_qr_data_uri(),
        new_backup_codes=None,
        remaining_backup_count=current_user.remaining_backup_codes_count(),
        admin_2fa_enforced=bool(current_user.is_admin and current_app.config.get('ENFORCE_ADMIN_2FA', True)),
    )


@auth_bp.route('/2fa/backup-codes', methods=['POST'])
@login_required
def regenerate_backup_codes():
    """Regenerate single-use 2FA backup recovery codes after password confirmation."""
    if not current_user.totp_enabled:
        flash('Enable 2FA first before generating backup codes.', 'error')
        return redirect(url_for('auth.setup_2fa'))

    password = request.form.get('password', '')
    if not current_user.check_password(password):
        flash('Current password is required to regenerate backup codes.', 'error')
        return redirect(url_for('auth.setup_2fa'))

    backup_codes = current_user.generate_backup_codes()
    db.session.add(Activity(
        actor_id=current_user.id,
        event_type=Activity.EVT_2FA_UPDATED,
        details=f"2FA backup codes regenerated for user {current_user.username}",
    ))
    db.session.commit()
    flash('Generated 8 new single-use backup codes. Save them securely!', 'success')
    return render_template(
        'auth/setup_2fa.html',
        totp_secret=current_user.totp_secret,
        totp_uri=current_user.get_totp_uri(),
        qr_data_uri=current_user.get_totp_qr_data_uri(),
        new_backup_codes=backup_codes,
        remaining_backup_count=current_user.remaining_backup_codes_count(),
        admin_2fa_enforced=bool(current_user.is_admin and current_app.config.get('ENFORCE_ADMIN_2FA', True)),
    )


@auth_bp.route('/2fa/disable', methods=['POST'])
@login_required
def disable_2fa():
    """Disable TOTP 2FA (blocked for admins when ENFORCE_ADMIN_2FA is active)."""
    if current_user.is_admin and current_app.config.get('ENFORCE_ADMIN_2FA', True):
        flash('Administrators cannot disable 2FA while mandatory admin 2FA policy is active.', 'error')
        return redirect(url_for('auth.setup_2fa'))

    password = request.form.get('password', '')
    code = request.form.get('code', '').strip()
    if not current_user.check_password(password) or not current_user.verify_totp(code):
        flash('Current password and valid 2FA code are required to disable 2FA.', 'error')
        return redirect(url_for('auth.setup_2fa'))

    current_user.totp_enabled = False
    current_user.totp_secret = None
    current_user.totp_backup_codes = None
    db.session.add(Activity(
        actor_id=current_user.id,
        event_type=Activity.EVT_2FA_UPDATED,
        details=f"TOTP 2FA disabled for user {current_user.username}",
    ))
    db.session.commit()
    EmailService.send_security_alert(
        current_user,
        'Two-Factor Authentication (2FA) was disabled on your account',
        client_ip=request.remote_addr or '127.0.0.1',
    )
    flash('Two-Factor Authentication has been disabled.', 'info')
    return redirect(url_for('auth.setup_2fa'))


@auth_bp.route('/logout', methods=['POST'])
@login_required
def logout():
    """Log out current user."""
    logout_user()
    flash('You have been logged out securely.', 'info')
    return redirect(url_for('auth.login'))
