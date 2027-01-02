"""Outgoing webhook validation, HMAC-SHA256 signing, and SSRF-safe delivery service."""

import hashlib
import hmac
import ipaddress
import json
import logging
import socket
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timezone

from flask import current_app

from extensions import db
from models.features import OutgoingWebhook, WebhookDelivery

logger = logging.getLogger(__name__)


class WebhookService:
    """Manages outgoing webhook dispatch with HMAC signatures and delivery audit logs."""

    @staticmethod
    def validate_target_url(url):
        """Validate target URL and guard against SSRF to private/loopback networks."""
        if not url or not isinstance(url, str):
            return False, 'Webhook URL is required.'
        parsed = urllib.parse.urlparse(url.strip())
        if parsed.scheme not in ('http', 'https') or not parsed.hostname:
            return False, 'Webhook URL must use http:// or https:// with a valid hostname.'

        allow_private = bool(current_app.config.get('WEBHOOK_ALLOW_PRIVATE_IPS', False))
        if not allow_private:
            hostname = parsed.hostname.lower()
            # SSRF blocklist string check, not a socket bind.
            if hostname in ('localhost', '127.0.0.1', '::1', '0.0.0.0', 'metadata.google.internal'):  # nosec B104
                return False, 'Webhook URL cannot target loopback or internal metadata hosts.'
            try:
                infos = socket.getaddrinfo(hostname, None)
                for info in infos:
                    ip = ipaddress.ip_address(info[4][0])
                    if ip.is_private or ip.is_loopback or ip.is_link_local or ip.is_multicast or ip.is_reserved:
                        return False, 'Webhook URL cannot resolve to a private or reserved IP address.'
            except OSError:
                # If DNS cannot resolve right now, allow saving for offline dev unless numeric private IP
                try:
                    ip = ipaddress.ip_address(hostname)
                    if ip.is_private or ip.is_loopback or ip.is_link_local or ip.is_reserved:
                        return False, 'Webhook URL cannot target a private or reserved IP address.'
                except ValueError:
                    pass
        return True, None

    @staticmethod
    def sign_payload(secret, body_bytes):
        """Return sha256=<hex> HMAC signature for webhook payloads."""
        if not secret:
            return ''
        digest = hmac.new(secret.encode('utf-8'), body_bytes, hashlib.sha256).hexdigest()
        return f'sha256={digest}'

    @classmethod
    def deliver(cls, webhook, event_type, payload, timeout=4):
        """Send a single webhook event and record a WebhookDelivery audit row."""
        body_dict = {
            'event': event_type,
            'timestamp': datetime.now(timezone.utc).isoformat(),
            'data': payload,
        }
        body_bytes = json.dumps(body_dict, default=str).encode('utf-8')

        headers = {
            'Content-Type': 'application/json',
            'User-Agent': 'IntelliTrack-Webhooks/1.0',
            'X-IntelliTrack-Event': event_type,
        }
        sig = cls.sign_payload(webhook.secret, body_bytes)
        if sig:
            headers['X-IntelliTrack-Signature-256'] = sig

        start = time.monotonic()
        status_code = None
        success = False
        excerpt = ''
        err = ''

        ok_url, url_err = cls.validate_target_url(webhook.target_url)
        if not ok_url:
            err = url_err
        elif current_app.config.get('TESTING') and not current_app.config.get('WEBHOOK_DELIVER_IN_TESTS'):
            # Avoid outbound calls during standard unit tests; record simulated delivery cleanly
            status_code = 200
            success = True
            excerpt = 'simulated-test-delivery'
        else:
            req = urllib.request.Request(webhook.target_url, data=body_bytes, headers=headers, method='POST')
            try:
                # URL scheme is restricted to http/https by validate_target_url.
                with urllib.request.urlopen(req, timeout=timeout) as resp:  # nosec B310
                    status_code = resp.status
                    success = 200 <= resp.status < 300
                    excerpt = (resp.read(300) or b'').decode('utf-8', errors='replace')[:280]
            except urllib.error.HTTPError as exc:
                status_code = exc.code
                err = f'HTTP {exc.code}: {exc.reason}'[:280]
            except Exception as exc:
                err = f'{exc.__class__.__name__}: {exc}'[:280]

        duration_ms = int((time.monotonic() - start) * 1000)
        delivery = WebhookDelivery(
            webhook_id=webhook.id,
            event_type=event_type,
            status_code=status_code,
            success=success,
            response_excerpt=excerpt,
            error_message=err,
            duration_ms=duration_ms,
        )
        db.session.add(delivery)
        db.session.commit()
        return delivery

    @classmethod
    def dispatch_event(cls, event_type, payload):
        """Dispatch an event to all active outgoing webhooks subscribed to it. Never raises."""
        try:
            hooks = OutgoingWebhook.query.filter_by(is_active=True).all()
            deliveries = []
            for hook in hooks:
                if hook.subscribes_to(event_type):
                    deliveries.append(cls.deliver(hook, event_type, payload))
            return deliveries
        except Exception:
            logger.exception('Outgoing webhook dispatch failed for %s', event_type)
            db.session.rollback()
            return []
