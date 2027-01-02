"""CI/CD dashboard service: workflow parser, cached GitHub Actions feed, and runtime snapshot."""

import json
import os
import re
import sys
import time
import urllib.error
import urllib.request
from datetime import datetime, timezone

from flask import current_app
from sqlalchemy import text

from extensions import db

_ACTIONS_CACHE = {
    'repo': None,
    'fetched_at': 0.0,
    'payload': None,
}


def parse_workflow_stages(root_path):
    """Parse .github/workflows/ci-security.yml without requiring PyYAML."""
    wf_path = os.path.join(root_path, '.github', 'workflows', 'ci-security.yml')
    result = {
        'name': 'CI & Security Checks',
        'file_exists': os.path.isfile(wf_path),
        'branches': ['main'],
        'steps': [],
    }
    if not result['file_exists']:
        return result

    try:
        with open(wf_path, 'r', encoding='utf-8') as f:
            lines = f.read().splitlines()
    except OSError:
        return result

    for line in lines:
        stripped = line.strip()
        if stripped.startswith('name:') and result['name'] == 'CI & Security Checks':
            val = stripped.split(':', 1)[1].strip().strip('"\'')
            if val:
                result['name'] = val
        elif stripped.startswith('branches:') and '[' in stripped and ']' in stripped:
            inside = stripped.split('[', 1)[1].rsplit(']', 1)[0]
            parsed = [b.strip().strip('"\'') for b in inside.split(',') if b.strip()]
            if parsed and len(parsed) >= len(result['branches']):
                result['branches'] = parsed
        elif stripped.startswith('- name:'):
            step_name = stripped.split(':', 1)[1].strip().strip('"\'')
            if step_name:
                result['steps'].append(step_name)

    return result


def fetch_github_actions_runs(repo_full_name, force_refresh=False):
    """
    Fetch recent workflow runs from the GitHub Actions API.
    Uses 60s TTL when GITHUB_TOKEN is configured, 300s TTL for unauthenticated public calls.
    Falls back cleanly when offline, rate-limited, or invalid repo.
    """
    now = time.time()
    token = current_app.config.get('GITHUB_TOKEN')
    ttl = 60 if token else 300

    if (
        not force_refresh
        and _ACTIONS_CACHE['repo'] == repo_full_name
        and _ACTIONS_CACHE['payload'] is not None
        and (now - _ACTIONS_CACHE['fetched_at']) < ttl
    ):
        cached = dict(_ACTIONS_CACHE['payload'])
        cached['cache_age_seconds'] = int(now - _ACTIONS_CACHE['fetched_at'])
        cached['cached'] = True
        return cached

    if not repo_full_name or '/' not in repo_full_name:
        return {
            'available': False,
            'source': 'fallback',
            'runs': [],
            'error': 'GITHUB_REPO is not configured.',
            'fetched_at': datetime.now(timezone.utc).replace(tzinfo=None).isoformat(),
            'cache_age_seconds': 0,
            'cached': False,
        }

    # During tests, avoid live outbound HTTP unless explicitly enabled
    if current_app.config.get('TESTING') and not current_app.config.get('CICD_FETCH_IN_TESTS'):
        return {
            'available': False,
            'source': 'fallback',
            'runs': [],
            'error': 'Live GitHub fetch disabled in test mode.',
            'fetched_at': datetime.now(timezone.utc).replace(tzinfo=None).isoformat(),
            'cache_age_seconds': 0,
            'cached': False,
        }

    url = f'https://api.github.com/repos/{repo_full_name}/actions/runs?per_page=15'
    if not url.startswith('https://'):
        raise ValueError('Only HTTPS GitHub API URLs are allowed.')
    headers = {
        'Accept': 'application/vnd.github+json',
        'User-Agent': 'IntelliTrack-CICD-Dashboard/1.0',
    }
    if token:
        headers['Authorization'] = f'Bearer {token}'

    req = urllib.request.Request(url, headers=headers, method='GET')
    try:
        # HTTPS scheme is strictly verified immediately above.
        with urllib.request.urlopen(req, timeout=5) as resp:  # nosec B310
            raw = json.loads(resp.read().decode('utf-8'))
        runs = []
        for r in raw.get('workflow_runs', [])[:15]:
            duration_s = None
            created_at = r.get('run_started_at') or r.get('created_at')
            updated_at = r.get('updated_at')
            if created_at and updated_at:
                try:
                    t0 = datetime.fromisoformat(created_at.replace('Z', '+00:00'))
                    t1 = datetime.fromisoformat(updated_at.replace('Z', '+00:00'))
                    duration_s = max(0, int((t1 - t0).total_seconds()))
                except ValueError:
                    duration_s = None
            head_sha = (r.get('head_sha') or '')[:7]
            runs.append({
                'id': r.get('id'),
                'name': r.get('name') or 'CI',
                'status': r.get('status') or 'unknown',
                'conclusion': r.get('conclusion') or '',
                'branch': r.get('head_branch') or '',
                'event': r.get('event') or '',
                'sha': head_sha,
                'commit_title': ((r.get('head_commit') or {}).get('message') or '').splitlines()[0][:80]
                if (r.get('head_commit') or {}).get('message') else '',
                'actor': ((r.get('actor') or {}).get('login')) or '',
                'url': r.get('html_url') or f'https://github.com/{repo_full_name}/actions',
                'created_at': r.get('created_at') or '',
                'duration_seconds': duration_s,
            })
        payload = {
            'available': True,
            'source': 'github_api_auth' if token else 'github_api_public',
            'runs': runs,
            'error': None,
            'fetched_at': datetime.now(timezone.utc).replace(tzinfo=None).strftime('%Y-%m-%d %H:%M:%S UTC'),
            'cache_age_seconds': 0,
            'cached': False,
        }
    except urllib.error.HTTPError as exc:
        remaining = exc.headers.get('X-RateLimit-Remaining') if exc.headers else None
        reason = str(exc.reason or '').strip()
        if exc.code == 403 and (remaining == '0' or 'rate limit' in reason.lower()):
            err_msg = (
                'GitHub API rate limit reached (HTTP 403). '
                'Add GITHUB_TOKEN in Render Environment for 5,000 req/hr.'
            )
        elif exc.code == 401:
            err_msg = (
                'GitHub API returned HTTP 401 (Unauthorized). '
                'Check GITHUB_TOKEN in Render Environment.'
            )
        else:
            err_msg = f'GitHub API returned HTTP {exc.code} ({reason or "error"}). Showing DB & workflow fallback.'
        exc.close()
        payload = {
            'available': False,
            'source': 'fallback',
            'runs': [],
            'error': err_msg,
            'fetched_at': datetime.now(timezone.utc).replace(tzinfo=None).strftime('%Y-%m-%d %H:%M:%S UTC'),
            'cache_age_seconds': 0,
            'cached': False,
        }
    except (urllib.error.URLError, TimeoutError, ValueError, OSError) as exc:
        payload = {
            'available': False,
            'source': 'fallback',
            'runs': [],
            'error': f'GitHub API unavailable ({exc.__class__.__name__}). Showing DB & workflow fallback.',
            'fetched_at': datetime.now(timezone.utc).replace(tzinfo=None).strftime('%Y-%m-%d %H:%M:%S UTC'),
            'cache_age_seconds': 0,
            'cached': False,
        }

    _ACTIONS_CACHE['repo'] = repo_full_name
    _ACTIONS_CACHE['fetched_at'] = now
    _ACTIONS_CACHE['payload'] = payload
    return payload


def get_runtime_snapshot():
    """Return safe, non-secret operational metadata for the CI/CD page."""
    cfg = current_app.config
    db_dialect = db.engine.dialect.name if db.engine is not None else 'unknown'
    alembic_rev = 'unknown'
    db_ok = True
    try:
        row = db.session.execute(text('SELECT version_num FROM alembic_version LIMIT 1')).fetchone()
        alembic_rev = row[0] if row else 'none'
    except Exception:
        db.session.rollback()
        try:
            db.session.execute(text('SELECT 1'))
            alembic_rev = 'untracked'
        except Exception:
            db.session.rollback()
            db_ok = False

    return {
        'python_version': sys.version.split()[0],
        'flask_env': os.environ.get('FLASK_ENV', 'development'),
        'db_engine': 'PostgreSQL' if 'postgres' in db_dialect else db_dialect.upper(),
        'db_ok': db_ok,
        'alembic_revision': alembic_rev,
        'storage_backend': cfg.get('STORAGE_BACKEND', 'local'),
        'github_token_configured': bool(cfg.get('GITHUB_TOKEN')),
        'webhook_secret_configured': bool(cfg.get('GITHUB_WEBHOOK_SECRET')),
        'sendgrid_configured': bool(cfg.get('SENDGRID_API_KEY')) and not cfg.get('MAIL_SUPPRESS_SEND', True),
        'mail_suppressed': bool(cfg.get('MAIL_SUPPRESS_SEND', True)),
        'admin_2fa_enforced': bool(cfg.get('ENFORCE_ADMIN_2FA', True)),
        'repo': cfg.get('GITHUB_REPO', ''),
        'render_url': cfg.get('RENDER_DASHBOARD_URL', 'https://dashboard.render.com/'),
    }


def clear_cache():
    """Reset in-memory GitHub Actions cache (useful for manual refresh & tests)."""
    _ACTIONS_CACHE['repo'] = None
    _ACTIONS_CACHE['fetched_at'] = 0.0
    _ACTIONS_CACHE['payload'] = None
