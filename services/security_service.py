"""Security helpers: password strength, persistent rate limiting, EXIF stripping, ClamAV scanning."""

import io
import os
import re
import socket
import struct
import time
import logging
from threading import Lock
from flask import current_app, has_app_context
from extensions import db
from models.security import RateLimitAttempt

logger = logging.getLogger(__name__)

PASSWORD_SPECIAL_RE = re.compile(r'[^A-Za-z0-9]')


def validate_password_strength(password, min_length=None):
    """Enforce strong password rules (length + upper, lower, digit, symbol).

    Returns (is_valid: bool, error_message: str | None).
    """
    if min_length is None:
        if has_app_context():
            min_length = current_app.config.get('PASSWORD_MIN_LENGTH', 8)
        else:
            min_length = 8

    if not password or len(password) < min_length:
        return False, f'Password must be at least {min_length} characters long.'
    if not re.search(r'[A-Z]', password):
        return False, 'Password must include at least one uppercase letter.'
    if not re.search(r'[a-z]', password):
        return False, 'Password must include at least one lowercase letter.'
    if not re.search(r'[0-9]', password):
        return False, 'Password must include at least one number.'
    if not PASSWORD_SPECIAL_RE.search(password):
        return False, 'Password must include at least one special character (e.g. !@#$%).'
    return True, None


class PersistentRateLimiter:
    """Sliding-window rate limiter backed by SQLite/SQLAlchemy (with optional Redis).

    Tracks both IP address and target identifier (such as email) so rotating IPs
    cannot brute-force a single account, and counters persist across restarts.
    """

    def __init__(self):
        self._lock = Lock()

    @staticmethod
    def _build_keys(ip_address, email=None):
        keys = []
        if ip_address:
            keys.append(f'ip:{ip_address}')
        if email:
            normalized = email.strip().lower()
            if normalized:
                keys.append(f'email:{normalized}')
        return keys

    def is_limited(self, ip_address, email=None, max_attempts=5, window_seconds=60):
        """Return True if IP or email exceeded max_attempts within window_seconds; otherwise record attempt."""
        now = time.time()
        cutoff = now - window_seconds
        keys = self._build_keys(ip_address, email)
        if not keys:
            return False

        with self._lock:
            # Prune expired entries for the relevant keys
            RateLimitAttempt.query.filter(
                RateLimitAttempt.key.in_(keys),
                RateLimitAttempt.created_at < cutoff,
            ).delete(synchronize_session=False)

            # Check if any key has reached the threshold
            for k in keys:
                count = RateLimitAttempt.query.filter(
                    RateLimitAttempt.key == k,
                    RateLimitAttempt.created_at >= cutoff,
                ).count()
                if count >= max_attempts:
                    db.session.commit()
                    return True

            # Record current attempt for all keys
            for k in keys:
                db.session.add(RateLimitAttempt(key=k, created_at=now))
            db.session.commit()
            return False

    def reset(self, ip_address, email=None):
        """Clear recorded attempts for IP and optional email."""
        keys = self._build_keys(ip_address, email)
        if not keys:
            return
        with self._lock:
            try:
                RateLimitAttempt.query.filter(
                    RateLimitAttempt.key.in_(keys)
                ).delete(synchronize_session=False)
                db.session.commit()
            except Exception:
                db.session.rollback()


def strip_image_exif(file_path, ext):
    """Strip EXIF/GPS/embedded metadata from uploaded images using Pillow."""
    if ext not in {'png', 'jpg', 'jpeg', 'gif'}:
        return True
    try:
        from PIL import Image
        with Image.open(file_path) as img:
            # Skip re-encoding multi-frame animated GIFs to avoid breaking animation
            if getattr(img, 'is_animated', False):
                return True
            clean = Image.new(img.mode, img.size)
            clean.putdata(list(img.getdata()))
            fmt = 'JPEG' if ext in {'jpg', 'jpeg'} else ext.upper()
            save_kwargs = {}
            if fmt == 'JPEG':
                if clean.mode in ('RGBA', 'P'):
                    clean = clean.convert('RGB')
                save_kwargs['quality'] = 92
            clean.save(file_path, format=fmt, **save_kwargs)
        return True
    except Exception as exc:
        logger.warning("Failed to strip EXIF metadata from %s: %s", os.path.basename(file_path), exc)
        return False


def scan_file_with_clamav(file_path):
    """Scan an uploaded file using ClamAV daemon (INSTREAM) when CLAMAV_ENABLED=true.

    Returns (is_clean: bool, message: str).
    """
    enabled = current_app.config.get('CLAMAV_ENABLED', False) if has_app_context() else False
    if not enabled:
        return True, 'ClamAV scanning disabled'

    host = current_app.config.get('CLAMAV_HOST', '127.0.0.1')
    port = int(current_app.config.get('CLAMAV_PORT', 3310))

    try:
        with socket.create_connection((host, port), timeout=5) as sock:
            sock.sendall(b'zINSTREAM\x00')
            with open(file_path, 'rb') as f:
                while True:
                    chunk = f.read(8192)
                    if not chunk:
                        break
                    sock.sendall(struct.pack('!I', len(chunk)) + chunk)
            sock.sendall(struct.pack('!I', 0))
            response = sock.recv(4096).decode('utf-8', errors='replace').strip('\x00\r\n ')

        if response.endswith('OK'):
            return True, 'Clean'
        logger.warning("Security Alert: ClamAV detected malware in upload (%s)", response)
        return False, f'Malware scan failed: {response}'
    except Exception as exc:
        logger.error("ClamAV scan error (%s:%s): %s", host, port, exc)
        return False, 'Upload blocked: Malware scanner unavailable while CLAMAV_ENABLED=true.'
