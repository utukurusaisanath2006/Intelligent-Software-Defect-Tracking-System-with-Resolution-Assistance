"""Application configuration classes."""

import os
from datetime import timedelta
from dotenv import load_dotenv

load_dotenv()

basedir = os.path.abspath(os.path.dirname(__file__))


def normalize_database_url(raw_url):
    """Normalize DATABASE_URL for SQLAlchemy 2.x (handles postgres:// and relative SQLite paths)."""
    if not raw_url:
        return None
    if raw_url.startswith('postgres://'):
        return 'postgresql://' + raw_url[len('postgres://'):]
    if raw_url.startswith('sqlite:///') and not os.path.isabs(raw_url[10:]):
        return 'sqlite:///' + os.path.join(basedir, raw_url[10:])
    return raw_url


_default_db_uri = normalize_database_url(os.environ.get('DATABASE_URL')) or (
    'sqlite:///' + os.path.join(basedir, 'instance', 'intellitrack.db')
)

INSECURE_SECRET_KEYS = {
    '',
    'dev-secret-key-change-in-production',
    'change-me-in-production',
    'secret',
}


class Config:
    """Base configuration."""
    SECRET_KEY = os.environ.get('SECRET_KEY', 'dev-secret-key-change-in-production')
    SQLALCHEMY_DATABASE_URI = _default_db_uri
    SQLALCHEMY_TRACK_MODIFICATIONS = False
    WTF_CSRF_ENABLED = True
    UPLOAD_FOLDER = os.path.join(basedir, os.environ.get('UPLOAD_FOLDER', 'uploads'))
    MAX_CONTENT_LENGTH = int(os.environ.get('MAX_CONTENT_LENGTH', 16 * 1024 * 1024))
    ITEMS_PER_PAGE = 20
    USE_ML = os.environ.get('USE_ML', 'true').lower() not in ('false', '0', 'no')
    AUTO_ASSIGN = os.environ.get('AUTO_ASSIGN', 'true').lower() not in ('false', '0', 'no')
    ALLOWED_EXTENSIONS = {'png', 'jpg', 'jpeg', 'gif', 'pdf', 'txt', 'log', 'zip'}

    # Session cookie hardening & sliding idle expiration
    PERMANENT_SESSION_LIFETIME = timedelta(minutes=60)
    SESSION_COOKIE_HTTPONLY = True
    SESSION_COOKIE_SAMESITE = 'Lax'
    SESSION_COOKIE_SECURE = False
    HSTS_ENABLED = False
    HSTS_MAX_AGE = 31536000

    # Rate limiting & Reverse Proxy (ProxyFix)
    RATELIMIT_STORAGE_URI = os.environ.get('RATELIMIT_STORAGE_URI', os.environ.get('REDIS_URL', 'memory://'))
    RATELIMIT_ENABLED = True
    RATELIMIT_HEADERS_ENABLED = True
    PROXY_FIX_X_FOR = int(os.environ.get('PROXY_FIX_X_FOR', 1))
    PROXY_FIX_X_PROTO = int(os.environ.get('PROXY_FIX_X_PROTO', 1))
    PROXY_FIX_X_HOST = int(os.environ.get('PROXY_FIX_X_HOST', 1))
    PROXY_FIX_X_PREFIX = int(os.environ.get('PROXY_FIX_X_PREFIX', 1))

    # Password policy, 2FA, Email Verification & Reset tokens
    PASSWORD_MIN_LENGTH = 8
    PASSWORD_RESET_EXPIRATION = int(os.environ.get('PASSWORD_RESET_EXPIRATION', 1800))
    EMAIL_VERIFICATION_EXPIRATION = int(os.environ.get('EMAIL_VERIFICATION_EXPIRATION', 86400))
    ENFORCE_ADMIN_2FA = os.environ.get('ENFORCE_ADMIN_2FA', 'true').lower() in ('true', '1', 'yes')
    TOTP_ENCRYPTION_KEY = os.environ.get('TOTP_ENCRYPTION_KEY', '')
    REQUIRE_EMAIL_VERIFICATION = os.environ.get('REQUIRE_EMAIL_VERIFICATION', 'true').lower() in ('true', '1', 'yes')

    # File Upload & Cloud Vault Hardening
    STRIP_IMAGE_EXIF = os.environ.get('STRIP_IMAGE_EXIF', 'true').lower() in ('true', '1', 'yes')
    CLAMAV_ENABLED = os.environ.get('CLAMAV_ENABLED', 'false').lower() in ('true', '1', 'yes')
    CLAMAV_HOST = os.environ.get('CLAMAV_HOST', '127.0.0.1')
    CLAMAV_PORT = int(os.environ.get('CLAMAV_PORT', 3310))
    STORAGE_BACKEND = os.environ.get('STORAGE_BACKEND', 'local').lower()
    S3_BUCKET = os.environ.get('S3_BUCKET', '')
    S3_REGION = os.environ.get('S3_REGION', 'us-east-1')
    S3_PRESIGN_EXPIRY = int(os.environ.get('S3_PRESIGN_EXPIRY', 300))

    # Email / SMTP configuration
    MAIL_SERVER = os.environ.get('MAIL_SERVER', 'localhost')
    MAIL_PORT = int(os.environ.get('MAIL_PORT', 587))
    MAIL_USE_TLS = os.environ.get('MAIL_USE_TLS', 'true').lower() in ('true', '1', 'yes')
    MAIL_USE_SSL = os.environ.get('MAIL_USE_SSL', 'false').lower() in ('true', '1', 'yes')
    MAIL_USERNAME = os.environ.get('MAIL_USERNAME', None)
    MAIL_PASSWORD = os.environ.get('MAIL_PASSWORD', None)
    MAIL_DEFAULT_SENDER = os.environ.get('MAIL_DEFAULT_SENDER', 'noreply@intellitrack.dev')
    MAIL_SUPPRESS_SEND = os.environ.get('MAIL_SUPPRESS_SEND', 'true').lower() in ('true', '1', 'yes')
    # Twilio SendGrid: when set (and MAIL_SUPPRESS_SEND is false) email goes through its API instead of SMTP
    SENDGRID_API_KEY = os.environ.get('SENDGRID_API_KEY') or None

    # CI/CD Dashboard, GitHub Integration & Outgoing Webhooks
    GITHUB_TOKEN = os.environ.get('GITHUB_TOKEN') or None
    GITHUB_WEBHOOK_SECRET = os.environ.get('GITHUB_WEBHOOK_SECRET') or None
    GITHUB_REPO = os.environ.get(
        'GITHUB_REPO',
        'utukurusaisanath2006/Intelligent-Software-Defect-Tracking-System-with-Resolution-Assistance',
    )
    RENDER_DASHBOARD_URL = os.environ.get('RENDER_DASHBOARD_URL', 'https://dashboard.render.com/')
    WEBHOOK_ALLOW_PRIVATE_IPS = os.environ.get('WEBHOOK_ALLOW_PRIVATE_IPS', 'false').lower() in ('true', '1', 'yes')

    @classmethod
    def init_app(cls, app):
        """Hook for environment-specific startup validation."""
        pass


class DevelopmentConfig(Config):
    """Development configuration."""
    DEBUG = True
    SQLALCHEMY_ECHO = False
    MAIL_SUPPRESS_SEND = os.environ.get('MAIL_SUPPRESS_SEND', 'true').lower() in ('true', '1', 'yes')


class TestingConfig(Config):
    """Testing configuration."""
    TESTING = True
    SQLALCHEMY_DATABASE_URI = 'sqlite:///:memory:'
    WTF_CSRF_ENABLED = False
    RATELIMIT_STORAGE_URI = 'memory://'
    ENFORCE_ADMIN_2FA = False
    REQUIRE_EMAIL_VERIFICATION = False
    SERVER_NAME = 'localhost'
    MAIL_SUPPRESS_SEND = True
    SENDGRID_API_KEY = None  # tests must never use a real key from .env


class ProductionConfig(Config):
    """Production configuration with strict secret and transport enforcement."""
    DEBUG = False
    SESSION_COOKIE_SECURE = True
    HSTS_ENABLED = True
    PREFERRED_URL_SCHEME = 'https'
    MAIL_SUPPRESS_SEND = os.environ.get('MAIL_SUPPRESS_SEND', 'false').lower() in ('true', '1', 'yes')

    @classmethod
    def init_app(cls, app):
        secret = app.config.get('SECRET_KEY', '')
        if not secret or secret in INSECURE_SECRET_KEYS or len(secret) < 32:
            raise RuntimeError(
                "Security Error: ProductionConfig requires a strong SECRET_KEY "
                "(at least 32 characters and not a default placeholder)."
            )


config = {
    'development': DevelopmentConfig,
    'testing': TestingConfig,
    'production': ProductionConfig,
    'default': DevelopmentConfig,
}
