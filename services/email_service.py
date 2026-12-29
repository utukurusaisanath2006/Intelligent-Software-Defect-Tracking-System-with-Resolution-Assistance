"""Email notification service: Twilio SendGrid API when a key is set, otherwise SMTP."""

import collections
import json
import smtplib
import logging
import time
import urllib.error
import urllib.request
from email.message import EmailMessage
from flask import current_app

logger = logging.getLogger(__name__)

SENDGRID_URL = 'https://api.sendgrid.com/v3/mail/send'
DEMO_DOMAIN = '@intellitrack.dev'  # seeded demo accounts: not real inboxes, never emailed for real


class EmailService:
    """Dispatches transactional email notifications."""

    # Bounded in-memory outbox populated only during tests (TESTING=True)
    outbox = collections.deque(maxlen=100)
    # Per-user throttle timestamps for security alert emails (max 1 alert per 15 min)
    _alert_timestamps = {}
    SECURITY_ALERT_COOLDOWN_SECONDS = 15 * 60

    @classmethod
    def send_email(cls, to_email, subject, body_text, body_html=None):
        """
        Send a single email securely using configured SMTP settings.

        Returns (success: bool, error_message: str or None)
        """
        if not to_email:
            return False, "Recipient email address is required"

        config = current_app.config
        suppress_send = config.get('MAIL_SUPPRESS_SEND', True)
        sender = config.get('MAIL_DEFAULT_SENDER', 'noreply@intellitrack.dev')
        server_host = config.get('MAIL_SERVER', 'localhost')
        server_port = config.get('MAIL_PORT', 587)
        use_tls = config.get('MAIL_USE_TLS', True)
        use_ssl = config.get('MAIL_USE_SSL', False)
        username = config.get('MAIL_USERNAME')
        password = config.get('MAIL_PASSWORD')

        msg = EmailMessage()
        msg['Subject'] = subject
        msg['From'] = sender
        msg['To'] = to_email
        msg.set_content(body_text)

        if body_html:
            msg.add_alternative(body_html, subtype='html')

        # Development / test mode: record in bounded outbox only during tests (avoids memory leak in prod)
        if suppress_send:
            if config.get('TESTING'):
                cls.outbox.append({
                    'to': to_email,
                    'from': sender,
                    'subject': subject,
                    'body_text': body_text,
                    'body_html': body_html,
                    'message': msg
                })
            logger.info("Email suppressed (dev/test mode): To=%s, Subject='%s'", to_email, subject)
            return True, None

        if to_email.lower().endswith(DEMO_DOMAIN):
            logger.warning('Email to %s skipped: %s is a demo domain, not a real inbox. Give the account a real address to receive mail.', to_email, DEMO_DOMAIN)
            return True, None

        # Twilio SendGrid (HTTPS API) takes over whenever an API key is configured
        api_key = config.get('SENDGRID_API_KEY')
        if api_key:
            return cls._send_via_sendgrid(api_key, sender, to_email, subject, body_text, body_html)

        # Network transmission via SMTP
        try:
            logger.info("Connecting to SMTP server %s:%s for recipient %s", server_host, server_port, to_email)
            if use_ssl:
                server = smtplib.SMTP_SSL(server_host, server_port, timeout=10)
            else:
                server = smtplib.SMTP(server_host, server_port, timeout=10)

            if use_tls and not use_ssl:
                server.starttls()

            if username and password:
                server.login(username, password)

            server.send_message(msg)
            server.quit()
            logger.info("Email dispatched successfully to %s: '%s'", to_email, subject)
            return True, None
        except Exception as e:
            # Handle failure gracefully so caller is never blocked or crashed
            logger.error("Failed to send email to %s: %s", to_email, str(e))
            return False, str(e)

    @staticmethod
    def _send_via_sendgrid(api_key, sender, to_email, subject, body_text, body_html=None):
        """Send one email through the SendGrid v3 API. Returns (success, error_message)."""
        content = [{'type': 'text/plain', 'value': body_text}]
        if body_html:
            content.append({'type': 'text/html', 'value': body_html})
        payload = {
            'personalizations': [{'to': [{'email': to_email}]}],
            'from': {'email': sender},
            'subject': subject,
            'content': content,
        }
        request = urllib.request.Request(
            SENDGRID_URL,
            data=json.dumps(payload).encode('utf-8'),
            headers={'Authorization': f'Bearer {api_key}', 'Content-Type': 'application/json'},
            method='POST',
        )
        try:
            # The URL is a fixed https constant, so the urlopen scheme warning does not apply.
            with urllib.request.urlopen(request, timeout=10) as response:  # nosec B310
                if 200 <= response.status < 300:
                    logger.info("Email sent via SendGrid to %s: '%s'", to_email, subject)
                    return True, None
                return False, f'SendGrid returned HTTP {response.status}'
        except urllib.error.HTTPError as e:
            detail = e.read().decode('utf-8', 'replace')[:300]  # SendGrid explains the refusal here
            logger.error('SendGrid send to %s failed: HTTP %s %s', to_email, e.code, detail)
            return False, f'HTTP {e.code}: {detail}'
        except Exception as e:
            logger.error('SendGrid send to %s failed: %s', to_email, e)
            return False, str(e)

    @classmethod
    def send_issue_assigned(cls, issue, assignee, actor):
        """Send email to newly assigned user."""
        if not assignee or not assignee.email:
            return False, "No assignee email"

        # Check user notification preference if defined
        if not getattr(assignee, 'email_notifications_enabled', True):
            return True, "User preference disabled"

        subject = f"[IntelliTrack] Assigned: {issue.issue_key} - {issue.title[:50]}"
        text = (
            f"Hello {assignee.first_name or assignee.username},\n\n"
            f"You have been assigned to issue {issue.issue_key} by {actor.full_name}:\n\n"
            f"Title: {issue.title}\n"
            f"Priority: {issue.priority.title()}\n"
            f"Severity: {issue.severity.title()}\n"
            f"Status: {issue.status_display}\n\n"
            f"Description:\n{issue.description or 'No description provided.'}\n\n"
            f"---\nIntelliTrack Defect Tracking System"
        )
        return cls.send_email(assignee.email, subject, text)

    @classmethod
    def send_ticket_raised(cls, issue, reporter, assignee, recipient):
        """Tell an admin a ticket was raised and who it was assigned to."""
        if not recipient or not recipient.email:
            return False, "No recipient email"
        if not getattr(recipient, 'email_notifications_enabled', True):
            return True, "User preference disabled"

        who = assignee.full_name if assignee else 'nobody yet'
        subject = f"[IntelliTrack] New ticket {issue.issue_key}: {issue.title[:50]}"
        text = (
            f"Hello {recipient.first_name or recipient.username},\n\n"
            f"{reporter.full_name} raised a new ticket:\n\n"
            f"Key: {issue.issue_key}\n"
            f"Title: {issue.title}\n"
            f"Severity: {issue.severity.title()}\n"
            f"Priority: {issue.priority.title()}\n"
            f"Assigned to: {who}\n\n"
            f"Description:\n{issue.description or 'No description provided.'}\n\n"
            f"---\nIntelliTrack Defect Tracking System"
        )
        return cls.send_email(recipient.email, subject, text)

    @classmethod
    def send_status_change(cls, issue, old_status, new_status, actor, recipient):
        """Send email notification on issue status transition."""
        if not recipient or not recipient.email:
            return False, "No recipient email"

        if not getattr(recipient, 'email_notifications_enabled', True):
            return True, "User preference disabled"

        old_display = old_status.replace('_', ' ').title()
        new_display = new_status.replace('_', ' ').title()
        subject = f"[IntelliTrack] Status Update: {issue.issue_key} -> {new_display}"
        text = (
            f"Hello {recipient.first_name or recipient.username},\n\n"
            f"The status of {issue.issue_key} has been updated by {actor.full_name}:\n\n"
            f"Title: {issue.title}\n"
            f"Old Status: {old_display}\n"
            f"New Status: {new_display}\n\n"
            f"---\nIntelliTrack Defect Tracking System"
        )
        return cls.send_email(recipient.email, subject, text)

    @classmethod
    def send_comment_added(cls, issue, comment, author, recipient):
        """Send email notification when a comment is posted."""
        if not recipient or not recipient.email:
            return False, "No recipient email"

        if not getattr(recipient, 'email_notifications_enabled', True):
            return True, "User preference disabled"

        subject = f"[IntelliTrack] New Comment on {issue.issue_key}"
        text = (
            f"Hello {recipient.first_name or recipient.username},\n\n"
            f"{author.full_name} posted a comment on {issue.issue_key} ({issue.title}):\n\n"
            f"\"{comment.body}\"\n\n"
            f"---\nIntelliTrack Defect Tracking System"
        )
        return cls.send_email(recipient.email, subject, text)

    @classmethod
    def send_release_notification(cls, release, actor, event='created', old_status=None, new_status=None):
        """Send email to all project members on release creation or status change."""
        from models.project import ProjectMembership

        members = ProjectMembership.query.filter_by(project_id=release.project_id).all()
        sent_emails = set()

        if event == 'created':
            subject = f"[IntelliTrack] New Release: {release.name} ({release.project.name})"
            for member in members:
                user = member.user
                if user and user.email and user.id != actor.id and user.email not in sent_emails:
                    sent_emails.add(user.email)
                    if getattr(user, 'email_notifications_enabled', True):
                        text = (
                            f"Hello {user.first_name or user.username},\n\n"
                            f"A new release milestone has been created by {actor.full_name} for project {release.project.name}:\n\n"
                            f"Release: {release.name}\n"
                            f"Version: {release.version or 'Milestone'}\n"
                            f"Status: {release.status.title()}\n"
                            f"Target Date: {release.release_date.strftime('%b %d, %Y') if release.release_date else 'Not set'}\n\n"
                            f"Description:\n{release.description or 'No description provided.'}\n\n"
                            f"---\nIntelliTrack Defect Tracking System"
                        )
                        cls.send_email(user.email, subject, text)

        elif event == 'status_changed':
            old_display = (old_status or '').replace('_', ' ').title()
            new_display = (new_status or '').replace('_', ' ').title()
            subject = f"[IntelliTrack] Release Status: {release.name} is now {new_display}"
            for member in members:
                user = member.user
                if user and user.email and user.id != actor.id and user.email not in sent_emails:
                    sent_emails.add(user.email)
                    if getattr(user, 'email_notifications_enabled', True):
                        text = (
                            f"Hello {user.first_name or user.username},\n\n"
                            f"Release milestone '{release.name}' status has been updated by {actor.full_name}:\n\n"
                            f"Old Status: {old_display}\n"
                            f"New Status: {new_display}\n\n"
                            f"---\nIntelliTrack Defect Tracking System"
                        )
                        cls.send_email(user.email, subject, text)

    @classmethod
    def send_security_alert(cls, user, event_summary, client_ip='', throttle=False):
        """Send a security alert email, optionally throttled to 1 per user per 15 minutes."""
        if not user or not getattr(user, 'email', None):
            return False, "No recipient email"
        if throttle:
            now = time.monotonic()
            # Prune stale entries so the dict stays bounded
            cutoff = now - cls.SECURITY_ALERT_COOLDOWN_SECONDS
            stale = [uid for uid, ts in cls._alert_timestamps.items() if ts < cutoff]
            for uid in stale:
                cls._alert_timestamps.pop(uid, None)
            last_sent = cls._alert_timestamps.get(user.id)
            if last_sent is not None and (now - last_sent) < cls.SECURITY_ALERT_COOLDOWN_SECONDS:
                logger.info("Security alert throttled for user_id=%s", user.id)
                return True, "Throttled"
            cls._alert_timestamps[user.id] = now
        subject = f"[IntelliTrack Security Alert] {event_summary}"
        text = (
            f"Hello {user.full_name},\n\n"
            f"A security-relevant event occurred on your IntelliTrack account:\n\n"
            f"Event: {event_summary}\n"
            f"Source IP: {client_ip or 'Unknown'}\n\n"
            f"If this was not you, please reset your password and sign out all devices immediately.\n\n"
            f"---\nIntelliTrack Security"
        )
        return cls.send_email(user.email, subject, text)
