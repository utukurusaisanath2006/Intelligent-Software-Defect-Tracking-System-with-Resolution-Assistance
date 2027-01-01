"""IntelliTrack Flask Application Factory and CLI commands."""

import os
import re
import secrets
import click
from datetime import datetime, timezone
from flask import Flask, render_template, request, jsonify, url_for, abort, session, g, redirect
from flask_login import current_user
from markupsafe import Markup, escape
from flask_wtf.csrf import CSRFError
from werkzeug.middleware.proxy_fix import ProxyFix
import config as config_module
from extensions import db, login_manager, csrf, migrate, limiter
import models  # Register all models for SQLAlchemy metadata and migrations
from routes import register_blueprints


def add_missing_columns():
    """Add columns the models have but an existing database table lacks.

    ``db.create_all()`` only creates missing tables, so a database made by an older
    version (such as the one shipped in ``instance/``) keeps its old columns and pages
    fail with "no such column". Only columns that can be added safely are handled:
    nullable ones, or ones with a server default. Returns the ``table.column`` names added.
    """
    from sqlalchemy import inspect, text

    inspector = inspect(db.engine)
    preparer = db.engine.dialect.identifier_preparer
    added = []
    for table in db.metadata.sorted_tables:
        if not inspector.has_table(table.name):
            continue
        existing = {col['name'] for col in inspector.get_columns(table.name)}
        for col in table.columns:
            if col.name in existing:
                continue
            default = getattr(col.server_default, 'arg', None)
            if not col.nullable and default is None:
                continue
            ddl = (f'ALTER TABLE {preparer.quote(table.name)} ADD COLUMN {preparer.quote(col.name)} '
                   f'{col.type.compile(dialect=db.engine.dialect)}')
            if default is not None:
                ddl += " DEFAULT '" + str(default).replace("'", "''") + "'"
                if not col.nullable:
                    ddl += ' NOT NULL'
            db.session.execute(text(ddl))
            added.append(f'{table.name}.{col.name}')
    db.session.commit()
    return added


def ensure_audit_triggers():
    """Install DB-level BEFORE UPDATE / BEFORE DELETE triggers on activities for tamper-proof auditing."""
    from sqlalchemy import inspect, text

    inspector = inspect(db.engine)
    if not inspector.has_table('activities'):
        return
    dialect = db.engine.dialect.name
    if dialect == 'sqlite':
        db.session.execute(text(
            "CREATE TRIGGER IF NOT EXISTS trg_activities_no_update "
            "BEFORE UPDATE ON activities "
            "BEGIN SELECT RAISE(ABORT, 'Audit log entries are append-only and cannot be modified.'); END;"
        ))
        db.session.execute(text(
            "CREATE TRIGGER IF NOT EXISTS trg_activities_no_delete "
            "BEFORE DELETE ON activities "
            "BEGIN SELECT RAISE(ABORT, 'Audit log entries are append-only and cannot be deleted.'); END;"
        ))
        db.session.commit()
    elif dialect == 'postgresql':
        db.session.execute(text(
            "CREATE OR REPLACE FUNCTION prevent_activity_mutation() RETURNS trigger AS $$ "
            "BEGIN RAISE EXCEPTION 'Audit log entries are append-only and cannot be modified or deleted.'; END; "
            "$$ LANGUAGE plpgsql;"
        ))
        db.session.execute(text(
            "DROP TRIGGER IF EXISTS trg_activities_no_update ON activities;"
        ))
        db.session.execute(text(
            "CREATE TRIGGER trg_activities_no_update BEFORE UPDATE ON activities "
            "FOR EACH ROW EXECUTE FUNCTION prevent_activity_mutation();"
        ))
        db.session.execute(text(
            "DROP TRIGGER IF EXISTS trg_activities_no_delete ON activities;"
        ))
        db.session.execute(text(
            "CREATE TRIGGER trg_activities_no_delete BEFORE DELETE ON activities "
            "FOR EACH ROW EXECUTE FUNCTION prevent_activity_mutation();"
        ))
        db.session.commit()


def create_app(config_name=None):
    """Application factory for IntelliTrack."""
    if config_name is None:
        config_name = os.environ.get('FLASK_ENV', 'development')

    app = Flask(__name__, instance_relative_config=True)
    config_cls = config_module.config.get(config_name, config_module.config['default'])
    app.config.from_object(config_cls)
    if os.environ.get('DATABASE_URL') and not app.config.get('TESTING'):
        app.config['SQLALCHEMY_DATABASE_URI'] = config_module.normalize_database_url(os.environ.get('DATABASE_URL'))

    # Run environment-specific startup validation (e.g., strong SECRET_KEY in production)
    if hasattr(config_cls, 'init_app'):
        config_cls.init_app(app)

    # Reverse-proxy IP/proto awareness (Nginx / Render / Cloudflare)
    app.wsgi_app = ProxyFix(
        app.wsgi_app,
        x_for=app.config.get('PROXY_FIX_X_FOR', 1),
        x_proto=app.config.get('PROXY_FIX_X_PROTO', 1),
        x_host=app.config.get('PROXY_FIX_X_HOST', 1),
        x_prefix=app.config.get('PROXY_FIX_X_PREFIX', 1),
    )

    # Ensure instance and upload directories exist
    os.makedirs(app.instance_path, exist_ok=True)
    os.makedirs(app.config['UPLOAD_FOLDER'], exist_ok=True)

    # Safe migration strategy for legacy attachments: copy files from static/uploads to secure UPLOAD_FOLDER without deleting originals
    legacy_upload_dir = os.path.join(app.root_path, 'static', 'uploads')
    if os.path.isdir(legacy_upload_dir) and os.path.abspath(app.config['UPLOAD_FOLDER']) != os.path.abspath(legacy_upload_dir):
        import shutil
        for fname in os.listdir(legacy_upload_dir):
            src_file = os.path.join(legacy_upload_dir, fname)
            dst_file = os.path.join(app.config['UPLOAD_FOLDER'], fname)
            if os.path.isfile(src_file) and not os.path.exists(dst_file):
                try:
                    shutil.copy2(src_file, dst_file)
                except Exception:
                    pass

    # Initialize extensions
    db.init_app(app)
    migrate.init_app(app, db, render_as_batch=True)
    login_manager.init_app(app)
    csrf.init_app(app)
    limiter.init_app(app)

    @limiter.request_filter
    def _exempt_standard_tests_from_limiter():
        return bool(app.config.get('TESTING', False) and not request.headers.get('X-Test-Rate-Limit'))

    # Register blueprints
    register_blueprints(app)

    @app.route('/health')
    def healthcheck():
        """Lightweight healthcheck endpoint for deployment platforms."""
        return jsonify({'status': 'ok'}), 200

    # Custom Jinja2 filters
    @app.template_filter('nl2br')
    def nl2br_filter(value):
        if not value:
            return ''
        # Join the escaped lines with a literal <br>. (Markup.replace would escape the
        # <br> itself and show it as text.) No user text is ever marked safe.
        return Markup('<br>').join(escape(line) for line in re.split(r'\r?\n', str(value)))

    # Context processors
    @app.context_processor
    def inject_global_data():
        unread_notifications = 0
        if current_user.is_authenticated:
            from services.notification_service import NotificationService
            try:
                unread_notifications = NotificationService.get_unread_count(current_user.id)
            except Exception:
                unread_notifications = 0

        def url_for_page(page_num):
            args = request.args.to_dict(flat=True)
            args['page'] = page_num
            return url_for(request.endpoint, **args)

        return {
            'now': datetime.now(timezone.utc).replace(tzinfo=None),
            'unread_notifications_count': unread_notifications,
            'app_name': 'IntelliTrack',
            'current_year': datetime.now(timezone.utc).replace(tzinfo=None).year,
            'url_for_page': url_for_page,
            'csp_nonce': getattr(g, 'csp_nonce', ''),
        }

    # Block direct unauthenticated access to legacy static/uploads directory, generate CSP nonce & manage session lifetime
    @app.before_request
    def pre_request_security_check():
        import time as _time
        g.csp_nonce = secrets.token_urlsafe(16)
        g._req_start = _time.monotonic()
        if request.path.startswith('/static/uploads/'):
            abort(404)
        if current_user.is_authenticated:
            session.permanent = True
            if (
                current_user.is_admin
                and app.config.get('ENFORCE_ADMIN_2FA', True)
                and not current_user.totp_enabled
                and request.endpoint not in {
                    'auth.setup_2fa', 'auth.logout', 'auth.logout_all',
                    'static', 'healthcheck', None,
                }
            ):
                return redirect(url_for('auth.setup_2fa'))

    # Security headers
    @app.after_request
    def set_security_headers(response):
        nonce = getattr(g, 'csp_nonce', '')
        response.headers['X-Content-Type-Options'] = 'nosniff'
        response.headers['X-Frame-Options'] = 'SAMEORIGIN'
        response.headers['Referrer-Policy'] = 'strict-origin-when-cross-origin'
        response.headers['X-Download-Options'] = 'noopen'
        if app.config.get('HSTS_ENABLED') or request.is_secure:
            max_age = int(app.config.get('HSTS_MAX_AGE', 31536000))
            response.headers['Strict-Transport-Security'] = f'max-age={max_age}; includeSubDomains; preload'
        csp_policy = (
            "default-src 'self'; "
            f"style-src 'self' 'nonce-{nonce}' https://fonts.googleapis.com; "
            "font-src 'self' https://fonts.gstatic.com data:; "
            "img-src 'self' data: https:; "
            f"script-src 'self' 'nonce-{nonce}' https://cdn.jsdelivr.net; "
            "object-src 'none'; "
            "base-uri 'self'; "
            "form-action 'self'; "
            "frame-ancestors 'self';"
        )
        response.headers['Content-Security-Policy'] = csp_policy
        # Record non-static request metrics into bounded APM ring buffer
        start = getattr(g, '_req_start', None)
        if start is not None and not request.path.startswith('/static/'):
            import time as _time
            from services import monitoring_service
            monitoring_service.record_request(
                method=request.method,
                path=request.path,
                endpoint=request.endpoint,
                status_code=response.status_code,
                duration_ms=(_time.monotonic() - start) * 1000.0,
            )
        return response

    # Error handlers & Security event logging
    @app.errorhandler(CSRFError)
    def handle_csrf_error(e):
        reason = getattr(e, 'description', 'CSRF token missing or invalid')
        app.logger.warning(f"Security Alert: CSRF validation failure on {request.path} from ip={request.remote_addr}: {reason}")
        if request.path.startswith('/api/'):
            return jsonify({'success': False, 'error': f'CSRF validation failed: {reason}'}), 400
        return render_template('errors/400.html', error=reason), 400

    @app.errorhandler(429)
    def rate_limit_exceeded(e):
        app.logger.warning(f"Security Alert: 429 Rate limit exceeded on {request.path} from ip={request.remote_addr}")
        if request.path.startswith('/api/'):
            return jsonify({'success': False, 'error': 'Rate limit exceeded. Please try again later.'}), 429
        return render_template('errors/400.html', error='Too many requests. Please wait a moment and try again.'), 429

    @app.errorhandler(403)
    def forbidden(e):
        actor = current_user.username if (hasattr(current_user, 'is_authenticated') and current_user.is_authenticated) else 'anonymous'
        app.logger.warning(f"Security Alert: 403 Forbidden access attempt on {request.path} by user='{actor}' from ip={request.remote_addr}")
        if request.path.startswith('/api/'):
            return jsonify({'success': False, 'error': 'Forbidden: Insufficient permissions'}), 403
        return render_template('errors/403.html'), 403

    @app.errorhandler(404)
    def page_not_found(e):
        if request.path.startswith('/api/'):
            return jsonify({'success': False, 'error': 'Resource not found'}), 404
        return render_template('errors/404.html'), 404

    @app.errorhandler(500)
    def internal_server_error(e):
        from services import monitoring_service
        monitoring_service.record_error(request.path, request.endpoint, e.__class__.__name__, str(e))
        if request.path.startswith('/api/'):
            return jsonify({'success': False, 'error': 'Internal server error'}), 500
        return render_template('errors/500.html'), 500

    # CLI commands
    @app.cli.command('init-db')
    def init_db_command():
        """Create all database tables."""
        with app.app_context():
            import models  # noqa: F401
            db.create_all()
            for name in add_missing_columns():
                click.echo(f"Added missing column {name}.")
            ensure_audit_triggers()
            click.echo("Initialized the database tables successfully.")

    @app.cli.command('seed-db')
    @click.option('--reset-accounts', is_flag=True, default=False,
                  help='Reset existing demo team accounts and merge legacy emails.')
    def seed_db_command(reset_accounts):
        """Seed the database with realistic demo data without overwriting existing records."""
        with app.app_context():
            import models  # noqa: F401
            db.create_all()
            for name in add_missing_columns():
                click.echo(f"Added missing column {name}.")
            ensure_audit_triggers()
            from seed import seed_database
            seed_database(force_reset=reset_accounts)
            click.echo("Database seeded successfully with demo projects, users, and issues.")

    @app.cli.command('check-deadlines')
    def check_deadlines_command():
        """Send approaching/overdue deadline and escalation alerts."""
        from services.notification_service import NotificationService
        res = NotificationService.check_and_notify_deadlines()
        click.echo(f"Deadline alerts sent: {res['overdue_alerts']} overdue, {res['approaching_alerts']} approaching.")

    @app.cli.command('seed-if-empty')
    def seed_if_empty_command():
        """Seed demo data only when the users table has no records yet."""
        with app.app_context():
            import models  # noqa: F401
            from models.user import User
            if User.query.first() is None:
                from seed import seed_database
                seed_database()
                click.echo("Empty database seeded successfully.")
            else:
                click.echo("Database already populated; skipping seed.")

    return app


app = create_app()

if __name__ == '__main__':
    port = int(os.environ.get('PORT', 5000))
    # Listening on all interfaces is intended when a platform such as Railway sets PORT.
    host = os.environ.get('HOST', '0.0.0.0' if os.environ.get('PORT') else '127.0.0.1')  # nosec B104
    debug = os.environ.get('FLASK_ENV', 'development') == 'development'
    app.run(host=host, port=port, debug=debug)
