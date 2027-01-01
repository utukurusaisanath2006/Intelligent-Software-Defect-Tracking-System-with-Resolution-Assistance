"""Lightweight in-process APM & system monitoring service (bounded memory for 512 MB hosts)."""

import collections
import os
import time
from datetime import datetime, timezone
from sqlalchemy import text
from extensions import db

_REQUEST_LOG = collections.deque(maxlen=300)
_ERROR_LOG = collections.deque(maxlen=50)
_STARTED_AT = datetime.now(timezone.utc)


def record_request(method, path, endpoint, status_code, duration_ms):
    """Record a completed non-static HTTP request."""
    _REQUEST_LOG.append({
        'method': method,
        'path': path[:120],
        'endpoint': endpoint or path[:80],
        'status': int(status_code),
        'duration_ms': round(float(duration_ms), 2),
        'ts': datetime.now(timezone.utc).strftime('%Y-%m-%d %H:%M:%S'),
    })


def record_error(path, endpoint, exc_type, message=''):
    """Record an unhandled server error (no request bodies or secrets)."""
    _ERROR_LOG.appendleft({
        'path': (path or '')[:120],
        'endpoint': endpoint or '',
        'exc_type': exc_type or 'Exception',
        'message': str(message or '')[:200],
        'ts': datetime.now(timezone.utc).strftime('%Y-%m-%d %H:%M:%S'),
    })


def _get_memory_mb():
    """Best-effort RSS memory reading without extra dependencies."""
    try:
        with open('/proc/self/statm', 'r', encoding='utf-8') as f:
            pages = int(f.read().split()[1])
        return round((pages * os.sysconf('SC_PAGE_SIZE')) / (1024 * 1024), 1)
    except Exception:
        return None


def _percentile(sorted_vals, pct):
    if not sorted_vals:
        return 0.0
    idx = min(len(sorted_vals) - 1, int(round((pct / 100.0) * (len(sorted_vals) - 1))))
    return round(sorted_vals[idx], 1)


def get_snapshot():
    """Return APM metrics, DB ping latency, status counts, slowest endpoints, and recent errors."""
    items = list(_REQUEST_LOG)
    durations = sorted(r['duration_ms'] for r in items)
    total = len(items)
    avg_ms = round(sum(durations) / total, 1) if total else 0.0
    p95_ms = _percentile(durations, 95)

    buckets = {'2xx': 0, '3xx': 0, '4xx': 0, '5xx': 0}
    ep_map = {}
    for r in items:
        code = r['status']
        if 200 <= code < 300:
            buckets['2xx'] += 1
        elif 300 <= code < 400:
            buckets['3xx'] += 1
        elif 400 <= code < 500:
            buckets['4xx'] += 1
        elif code >= 500:
            buckets['5xx'] += 1

        ep = r['endpoint']
        entry = ep_map.setdefault(ep, {'endpoint': ep, 'count': 0, 'total_ms': 0.0, 'max_ms': 0.0, 'errors': 0})
        entry['count'] += 1
        entry['total_ms'] += r['duration_ms']
        entry['max_ms'] = max(entry['max_ms'], r['duration_ms'])
        if code >= 500:
            entry['errors'] += 1

    slowest = sorted(
        [
            {
                'endpoint': v['endpoint'],
                'count': v['count'],
                'avg_ms': round(v['total_ms'] / v['count'], 1),
                'max_ms': round(v['max_ms'], 1),
                'errors': v['errors'],
            }
            for v in ep_map.values()
        ],
        key=lambda x: x['avg_ms'],
        reverse=True,
    )[:10]

    error_rate = round((buckets['5xx'] / total) * 100, 2) if total else 0.0

    # DB ping latency
    db_ping_ms = None
    db_ok = True
    t0 = time.monotonic()
    try:
        db.session.execute(text('SELECT 1'))
        db_ping_ms = round((time.monotonic() - t0) * 1000, 2)
    except Exception:
        db.session.rollback()
        db_ok = False

    uptime_min = max(0, int((datetime.now(timezone.utc) - _STARTED_AT).total_seconds() // 60))

    return {
        'requests_tracked': total,
        'avg_latency_ms': avg_ms,
        'p95_latency_ms': p95_ms,
        'error_rate_pct': error_rate,
        'status_buckets': buckets,
        'slowest_endpoints': slowest,
        'recent_errors': list(_ERROR_LOG)[:20],
        'db_ok': db_ok,
        'db_ping_ms': db_ping_ms,
        'memory_mb': _get_memory_mb(),
        'uptime_minutes': uptime_min,
    }


def clear_metrics():
    """Clear ring buffers (for unit tests)."""
    _REQUEST_LOG.clear()
    _ERROR_LOG.clear()
