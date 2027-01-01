"""User model with authentication support."""

from datetime import datetime
import base64
import hashlib
import io
import json
import os
import secrets
import pyotp
import qrcode
import qrcode.image.svg
from cryptography.fernet import Fernet, InvalidToken
from itsdangerous import URLSafeTimedSerializer, BadSignature, SignatureExpired
from flask import current_app
from werkzeug.security import generate_password_hash, check_password_hash
from flask_login import UserMixin
from extensions import db, login_manager, utcnow


_ENC_PREFIX = 'enc:'


def _get_totp_fernet():
    """Return a Fernet cipher from TOTP_ENCRYPTION_KEY or derived from SECRET_KEY."""
    explicit_key = (
        current_app.config.get('TOTP_ENCRYPTION_KEY')
        or os.environ.get('TOTP_ENCRYPTION_KEY', '')
    )
    if explicit_key:
        raw_key = explicit_key.encode('utf-8') if isinstance(explicit_key, str) else explicit_key
        return Fernet(raw_key)
    secret_key = current_app.config.get('SECRET_KEY') or ''
    derived = base64.urlsafe_b64encode(
        hashlib.sha256(f"intellitrack-totp:{secret_key}".encode('utf-8')).digest()
    )
    return Fernet(derived)


class EncryptedTOTPSecret(db.TypeDecorator):
    """Encrypt TOTP secrets at rest with Fernet while reading legacy plaintext values."""
    impl = db.String(256)
    cache_ok = True

    def process_bind_param(self, value, dialect):
        if value is None or value == '':
            return value
        if isinstance(value, str) and value.startswith(_ENC_PREFIX):
            return value
        token = _get_totp_fernet().encrypt(str(value).encode('utf-8')).decode('ascii')
        return f"{_ENC_PREFIX}{token}"

    def process_result_value(self, value, dialect):
        if value is None or value == '':
            return value
        if isinstance(value, str) and value.startswith(_ENC_PREFIX):
            raw_token = value[len(_ENC_PREFIX):].encode('ascii')
            try:
                return _get_totp_fernet().decrypt(raw_token).decode('utf-8')
            except InvalidToken:
                current_app.logger.warning(
                    "Unable to decrypt stored totp_secret; check TOTP_ENCRYPTION_KEY / SECRET_KEY."
                )
                return None
        return value


class User(UserMixin, db.Model):
    """Application user with role-based access."""

    __tablename__ = 'users'

    ROLE_ADMIN = 'admin'
    ROLE_PROJECT_MANAGER = 'project_manager'
    ROLE_DEVELOPER = 'developer'
    ROLE_QA_ENGINEER = 'qa_engineer'
    ROLE_REPORTER = 'reporter'
    VALID_ROLES = [ROLE_ADMIN, ROLE_PROJECT_MANAGER, ROLE_DEVELOPER, ROLE_QA_ENGINEER, ROLE_REPORTER]

    VALID_GENDERS = [
        ('', 'Prefer not to say'),
        ('female', 'Female'),
        ('male', 'Male'),
        ('non_binary', 'Non-binary'),
        ('other', 'Other'),
    ]

    id = db.Column(db.Integer, primary_key=True)
    username = db.Column(db.String(80), unique=True, nullable=False, index=True)
    email = db.Column(db.String(120), unique=True, nullable=False, index=True)
    password_hash = db.Column(db.String(256), nullable=False)
    first_name = db.Column(db.String(80), nullable=False, default='')
    last_name = db.Column(db.String(80), nullable=False, default='')
    gender = db.Column(db.String(30), nullable=False, default='')
    phone = db.Column(db.String(30), nullable=False, default='')
    job_title = db.Column(db.String(100), nullable=False, default='')
    department = db.Column(db.String(100), nullable=False, default='')
    location = db.Column(db.String(100), nullable=False, default='')
    bio = db.Column(db.Text, nullable=False, default='')
    role = db.Column(db.String(20), nullable=False, default=ROLE_REPORTER)
    is_active = db.Column(db.Boolean, default=True, nullable=False)
    email_verified = db.Column(db.Boolean, default=True, nullable=False)
    session_version = db.Column(db.Integer, default=1, nullable=False)
    totp_secret = db.Column(EncryptedTOTPSecret(), nullable=True)
    totp_enabled = db.Column(db.Boolean, default=False, nullable=False)
    totp_backup_codes = db.Column(db.Text, nullable=True)
    notify_assigned = db.Column(db.Boolean, default=True, nullable=False)
    notify_status = db.Column(db.Boolean, default=True, nullable=False)
    notify_comment = db.Column(db.Boolean, default=True, nullable=False)
    notify_transfer = db.Column(db.Boolean, default=True, nullable=False)
    created_at = db.Column(db.DateTime, default=utcnow, nullable=False)
    updated_at = db.Column(db.DateTime, default=utcnow, onupdate=utcnow)

    # Relationships
    reported_issues = db.relationship('Issue', foreign_keys='Issue.reporter_id', backref='reporter', lazy='dynamic')
    assigned_issues = db.relationship('Issue', foreign_keys='Issue.assignee_id', backref='assignee', lazy='dynamic')
    comments = db.relationship('Comment', backref='author', lazy='dynamic')
    activities = db.relationship('Activity', backref='actor', lazy='dynamic')
    notifications = db.relationship('Notification', backref='user', lazy='dynamic')
    memberships = db.relationship('ProjectMembership', backref='user', lazy='dynamic')

    def __init__(self, **kwargs):
        """Initialize User model, automatically hashing plaintext password if provided."""
        raw_password = kwargs.pop('password', None)
        super(User, self).__init__(**kwargs)
        if raw_password:
            self.set_password(raw_password)

    @property
    def password(self):
        """Prevent direct reading of plain password."""
        raise AttributeError("Password is a write-only property; raw passwords are not stored.")

    @password.setter
    def password(self, password):
        """Automatically hash password when assigned."""
        self.set_password(password)

    def set_password(self, password):   
        """Hash and store password."""
        self.password_hash = generate_password_hash(password)

    DELETED_EMAIL_DOMAIN = '@deleted.invalid'

    @classmethod
    def deleted_email_for(cls, user_id):
        """Placeholder address given to a deleted account."""
        return f'deleted_user_{user_id}{cls.DELETED_EMAIL_DOMAIN}'

    @property
    def is_deleted(self):
        """True for an account that was deleted (kept only so history still points at it)."""
        return not self.is_active and self.email == self.deleted_email_for(self.id)

    @classmethod
    def not_deleted(cls):
        """Query filter that leaves out deleted accounts."""
        return ~(cls.is_active.is_(False) & cls.email.like(f'deleted\\_user\\_%{cls.DELETED_EMAIL_DOMAIN}', escape='\\'))

    def get_id(self):
        """Include session_version in Flask-Login user ID to support global session invalidation."""
        return f"{self.id}:{self.session_version or 1}"

    def invalidate_sessions(self):
        """Rotate session_version so all previously issued session cookies become invalid."""
        self.session_version = (self.session_version or 1) + 1

    def check_password(self, password):
        """Verify password against hash."""
        return check_password_hash(self.password_hash, password)

    def generate_totp_secret(self):
        """Generate and store a new base32 TOTP secret."""
        self.totp_secret = pyotp.random_base32()
        return self.totp_secret

    def get_totp_uri(self):
        """Return otpauth:// provisioning URI for authenticator apps."""
        if not self.totp_secret:
            self.generate_totp_secret()
        return pyotp.TOTP(self.totp_secret).provisioning_uri(
            name=self.email,
            issuer_name='IntelliTrack',
        )

    def get_totp_qr_data_uri(self):
        """Render an SVG QR code data URI for authenticator app scanning."""
        img = qrcode.make(self.get_totp_uri(), image_factory=qrcode.image.svg.SvgPathImage)
        buf = io.BytesIO()
        img.save(buf)
        b64 = base64.b64encode(buf.getvalue()).decode('ascii')
        return f"data:image/svg+xml;base64,{b64}"

    def generate_backup_codes(self, count=8):
        """Generate single-use backup recovery codes, storing only hashes."""
        alphabet = 'ABCDEFGHJKLMNPQRSTUVWXYZ23456789'
        plain_codes = []
        hashed_codes = []
        for _ in range(count):
            part1 = ''.join(secrets.choice(alphabet) for _ in range(4))
            part2 = ''.join(secrets.choice(alphabet) for _ in range(4))
            code = f"{part1}-{part2}"
            plain_codes.append(code)
            hashed_codes.append(generate_password_hash(code))
        self.totp_backup_codes = json.dumps(hashed_codes)
        return plain_codes

    def consume_backup_code(self, code):
        """Verify and consume a single-use backup recovery code."""
        if not self.totp_backup_codes or not code:
            return False
        normalized = str(code).strip().upper()
        try:
            hashes = json.loads(self.totp_backup_codes)
        except (ValueError, TypeError):
            return False
        for idx, hashed in enumerate(hashes):
            if check_password_hash(hashed, normalized):
                remaining = hashes[:idx] + hashes[idx + 1:]
                self.totp_backup_codes = json.dumps(remaining)
                return True
        return False

    def remaining_backup_codes_count(self):
        """Return count of unused 2FA backup codes."""
        if not self.totp_backup_codes:
            return 0
        try:
            return len(json.loads(self.totp_backup_codes))
        except (ValueError, TypeError):
            return 0

    def verify_totp(self, code):
        """Verify a 6-digit TOTP authenticator code."""
        if not self.totp_secret or not code:
            return False
        cleaned = str(code).strip().replace(' ', '')
        return pyotp.TOTP(self.totp_secret).verify(cleaned, valid_window=1)

    def get_email_verification_token(self):
        """Create a signed, time-limited email verification token."""
        serializer = URLSafeTimedSerializer(current_app.config['SECRET_KEY'])
        return serializer.dumps(
            {'uid': self.id, 'email': self.email},
            salt='email-verify-salt',
        )

    @staticmethod
    def verify_email_token(token, max_age=None):
        """Verify an email confirmation token and return the User if valid."""
        if max_age is None:
            max_age = current_app.config.get('EMAIL_VERIFICATION_EXPIRATION', 86400)
        serializer = URLSafeTimedSerializer(current_app.config['SECRET_KEY'])
        try:
            data = serializer.loads(token, salt='email-verify-salt', max_age=max_age)
        except (BadSignature, SignatureExpired):
            return None
        user = db.session.get(User, data.get('uid'))
        if not user or user.email != data.get('email'):
            return None
        return user

    def get_reset_token(self):
        """Create a signed, time-limited password reset token bound to current password hash."""
        serializer = URLSafeTimedSerializer(current_app.config['SECRET_KEY'])
        pw_fp = hashlib.sha256(self.password_hash.encode('utf-8')).hexdigest()[:16]
        return serializer.dumps(
            {'uid': self.id, 'pwh': pw_fp},
            salt='password-reset-salt',
        )

    @staticmethod
    def verify_reset_token(token, max_age=None):
        """Verify reset token signature, expiry, and single-use password-hash binding."""
        if max_age is None:
            max_age = current_app.config.get('PASSWORD_RESET_EXPIRATION', 1800)
        serializer = URLSafeTimedSerializer(current_app.config['SECRET_KEY'])
        try:
            data = serializer.loads(token, salt='password-reset-salt', max_age=max_age)
        except (BadSignature, SignatureExpired):
            return None
        user = User.query.get(data.get('uid'))
        if not user or not user.is_active:
            return None
        pw_fp = hashlib.sha256(user.password_hash.encode('utf-8')).hexdigest()[:16]
        if pw_fp != data.get('pwh'):
            return None
        return user

    @property
    def full_name(self):
        """Return user's full name."""
        name = f"{self.first_name} {self.last_name}".strip()
        return name if name else self.username

    @property
    def initials(self):
        """Return user initials for avatar."""
        if self.first_name and self.last_name:
            return f"{self.first_name[0]}{self.last_name[0]}".upper()
        return self.username[:2].upper()

    @property
    def is_admin(self):
        return self.role == self.ROLE_ADMIN

    @property
    def is_project_manager(self):
        return self.role == self.ROLE_PROJECT_MANAGER

    @property
    def is_developer(self):
        return self.role == self.ROLE_DEVELOPER

    @property
    def is_qa_engineer(self):
        return self.role == self.ROLE_QA_ENGINEER

    @property
    def is_reporter(self):
        return self.role == self.ROLE_REPORTER

    @property
    def is_staff(self):
        """True for internal team roles (admin, project_manager, developer, qa_engineer)."""
        return self.role in (
            self.ROLE_ADMIN,
            self.ROLE_PROJECT_MANAGER,
            self.ROLE_DEVELOPER,
            self.ROLE_QA_ENGINEER,
        )

    def has_permission(self, permission_key):
        """Check custom permission matrix (admins always allowed)."""
        if self.is_admin:
            return True
        from models.enterprise import RolePermission, DEFAULT_PERMISSION_MATRIX
        row = RolePermission.query.filter_by(role=self.role, permission=permission_key).first()
        if row is not None:
            return bool(row.allowed)
        return bool(DEFAULT_PERMISSION_MATRIX.get(self.role, {}).get(permission_key, False))

    def has_project_access(self, project_id):
        """Check if user has access to a project."""
        if self.is_admin:
            return True
        from models.project import ProjectMembership
        return ProjectMembership.query.filter_by(
            user_id=self.id, project_id=project_id
        ).first() is not None

    def __repr__(self):
        return f'<User {self.username} ({self.role})>'


@login_manager.user_loader
def load_user(user_id):
    """Flask-Login user loader callback with session_version enforcement."""
    raw = str(user_id)
    if ':' in raw:
        uid_str, ver_str = raw.split(':', 1)
        try:
            uid, ver = int(uid_str), int(ver_str)
        except ValueError:
            return None
        user = db.session.get(User, uid)
        if not user or not user.is_active or (user.session_version or 1) != ver:
            return None
        return user
    try:
        user = db.session.get(User, int(raw))
        return user if (user and user.is_active) else None
    except ValueError:
        return None
