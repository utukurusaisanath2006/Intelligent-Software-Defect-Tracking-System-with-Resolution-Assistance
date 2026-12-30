"""Notification service for creating and managing in-app user notifications."""

import logging
import re
from datetime import datetime, timezone
from extensions import db
from models.notification import Notification
from models.project import ProjectMembership
from models.user import User

logger = logging.getLogger(__name__)

MENTION_RE = re.compile(r'(?<!\w)@([A-Za-z0-9_.-]{2,80})')


class NotificationService:
    """Manages in-app notifications."""

    @staticmethod
    def create_notification(user_id, message, issue_id=None, n_type='info'):
        """Create and persist a notification."""
        notification = Notification(
            user_id=user_id,
            issue_id=issue_id,
            type=n_type,
            message=message,
            is_read=False,
            created_at=datetime.now(timezone.utc).replace(tzinfo=None)
        )
        db.session.add(notification)
        return notification

    @staticmethod
    def get_user_notifications(user_id, unread_only=False, limit=20):
        """Fetch notifications for a user."""
        query = Notification.query.filter_by(user_id=user_id)
        if unread_only:
            query = query.filter_by(is_read=False)
        return query.order_by(Notification.created_at.desc()).limit(limit).all()

    @staticmethod
    def get_unread_count(user_id):
        """Count unread notifications for a user."""
        return Notification.query.filter_by(user_id=user_id, is_read=False).count()

    @staticmethod
    def mark_as_read(notification_id, user_id):
        """Mark a single notification as read."""
        n = Notification.query.filter_by(id=notification_id, user_id=user_id).first()
        if n:
            n.is_read = True
            db.session.commit()
            return True
        return False

    @staticmethod
    def mark_all_read(user_id):
        """Mark all unread notifications for a user as read."""
        updated = Notification.query.filter_by(user_id=user_id, is_read=False).update({'is_read': True})
        db.session.commit()
        return updated

    @classmethod
    def notify_issue_created(cls, issue, reporter):
        """Notify relevant project members about a new issue."""
        members = ProjectMembership.query.filter_by(project_id=issue.project_id).all()
        for member in members:
            if member.user_id != reporter.id:
                cls.create_notification(
                    user_id=member.user_id,
                    issue_id=issue.id,
                    n_type=Notification.TYPE_INFO,
                    message=f"New issue {issue.issue_key} was reported: {issue.title[:60]}"
                )
        db.session.commit()

    @classmethod
    def notify_admins_issue_needs_assignment(cls, issue, actor):
        """Notify active admins when an issue requires manual assignment."""

        admins = User.query.filter_by(
            role=User.ROLE_ADMIN,
            is_active=True
        ).all()

        for admin in admins:
            # Do not notify the admin who created the issue.
            if admin.id == actor.id:
                continue

            cls.create_notification(
                user_id=admin.id,
                issue_id=issue.id,
                n_type=Notification.TYPE_INFO,
                message=(
                    f"Issue {issue.issue_key} requires manual assignment. "
                    f"Severity: {issue.severity.title()}. "
                    f"Title: {issue.title[:60]}"
                )
            )

        db.session.commit()

    @classmethod
    def email_admins_ticket_raised(cls, issue, reporter):
        """Email every active admin that a ticket was raised and who it went to."""
        try:
            from services.email_service import EmailService
            admins = User.query.filter_by(role=User.ROLE_ADMIN, is_active=True).all()
            if not admins:
                logger.warning('Ticket %s raised but there is no active admin to email', issue.issue_key)
            for admin in admins:
                ok, note = EmailService.send_ticket_raised(issue, reporter, issue.assignee, admin)
                logger.info('Ticket-raised email for %s to admin %s: ok=%s %s',
                            issue.issue_key, admin.username, ok, note or '')
        except Exception:
            # email must never break ticket creation, but the reason must not vanish
            logger.exception('Could not email admins about %s', getattr(issue, 'issue_key', '?'))

    @classmethod
    def notify_issue_assigned(cls, issue, assignee, actor):
        """Notify assignee when assigned to an issue."""
        if assignee.id != actor.id and getattr(assignee, 'notify_assigned', True):
            cls.create_notification(
                user_id=assignee.id,
                issue_id=issue.id,
                n_type=Notification.TYPE_ASSIGNED,
                message=f"You have been assigned to {issue.issue_key}: {issue.title[:60]}"
            )
            db.session.commit()

            # Email notification (non-blocking failure handling)
            try:
                from services.email_service import EmailService
                EmailService.send_issue_assigned(issue, assignee, actor)
            except Exception:
                pass

    @classmethod
    def notify_status_change(cls, issue, old_status, new_status, actor):
        """Notify reporter and assignee when status changes."""
        old_display = old_status.replace('_', ' ').title()
        new_display = new_status.replace('_', ' ').title()
        msg = f"{issue.issue_key} status changed from {old_display} to {new_display}"

        candidate_ids = set()
        if issue.reporter_id and issue.reporter_id != actor.id:
            candidate_ids.add(issue.reporter_id)
        if issue.assignee_id and issue.assignee_id != actor.id:
            candidate_ids.add(issue.assignee_id)

        recipients = []
        for uid in candidate_ids:
            user = db.session.get(User, uid)
            if user and getattr(user, 'notify_status', True):
                recipients.append(user)
                cls.create_notification(
                    user_id=uid,
                    issue_id=issue.id,
                    n_type=Notification.TYPE_STATUS_CHANGED,
                    message=msg
                )
        db.session.commit()

        # Email notification (non-blocking failure handling)
        try:
            from services.email_service import EmailService
            for user in recipients:
                EmailService.send_status_change(issue, old_status, new_status, actor, user)
        except Exception:
            pass

    @classmethod
    def notify_comment_added(cls, issue, comment, author):
        """Notify issue reporter, assignee, and @mentioned teammates when a comment is added."""
        candidate_ids = set()
        if issue.reporter_id and issue.reporter_id != author.id:
            candidate_ids.add(issue.reporter_id)
        if issue.assignee_id and issue.assignee_id != author.id:
            candidate_ids.add(issue.assignee_id)

        # Parse @username mentions inside comment body
        mentioned_usernames = set(MENTION_RE.findall(comment.body or ''))
        mentioned_users = []
        if mentioned_usernames:
            for uname in mentioned_usernames:
                u = User.query.filter_by(username=uname, is_active=True).first()
                if u and u.id != author.id and u.has_project_access(issue.project_id):
                    mentioned_users.append(u)

        mentioned_ids = {u.id for u in mentioned_users}
        msg = f"New comment on {issue.issue_key} by {author.full_name}: {comment.body[:60]}"
        recipients = []
        for uid in candidate_ids - mentioned_ids:
            user = db.session.get(User, uid)
            if user and getattr(user, 'notify_comment', True):
                recipients.append(user)
                cls.create_notification(
                    user_id=uid,
                    issue_id=issue.id,
                    n_type=Notification.TYPE_COMMENTED,
                    message=msg
                )

        for user in mentioned_users:
            if getattr(user, 'notify_comment', True):
                recipients.append(user)
                cls.create_notification(
                    user_id=user.id,
                    issue_id=issue.id,
                    n_type=Notification.TYPE_COMMENTED,
                    message=f"{author.full_name} mentioned you on {issue.issue_key}: {comment.body[:60]}"
                )

        db.session.commit()

        # Email notification (non-blocking failure handling)
        try:
            from services.email_service import EmailService
            for user in recipients:
                EmailService.send_comment_added(issue, comment, author, user)
        except Exception:
            pass

        from services.webhook_service import WebhookService
        WebhookService.dispatch_event('comment.created', {
            'issue_key': issue.issue_key,
            'comment_id': comment.id,
            'parent_id': comment.parent_id,
            'author': author.username,
            'excerpt': (comment.body or '')[:140],
        })

    @classmethod
    def notify_release_created(cls, release, actor):
        """Notify project members about a new release."""
        members = ProjectMembership.query.filter_by(project_id=release.project_id).all()
        msg = f"New release '{release.name}' ({release.version or 'Milestone'}) created for project {release.project.name}."
        for member in members:
            if member.user_id != actor.id:
                cls.create_notification(
                    user_id=member.user_id,
                    n_type=Notification.TYPE_INFO,
                    message=msg
                )
        db.session.commit()

        # Email notification (non-blocking failure handling)
        try:
            from services.email_service import EmailService
            EmailService.send_release_notification(release, actor, event='created')
        except Exception:
            pass

    @classmethod
    def notify_release_status_changed(cls, release, old_status, new_status, actor):
        """Notify project members when release status changes."""
        members = ProjectMembership.query.filter_by(project_id=release.project_id).all()
        old_display = old_status.replace('_', ' ').title()
        new_display = new_status.replace('_', ' ').title()
        msg = f"Release '{release.name}' status updated from {old_display} to {new_display}."
        for member in members:
            if member.user_id != actor.id:
                cls.create_notification(
                    user_id=member.user_id,
                    n_type=Notification.TYPE_INFO,
                    message=msg
                )
        db.session.commit()

        # Email notification (non-blocking failure handling)
        try:
            from services.email_service import EmailService
            EmailService.send_release_notification(release, actor, event='status_changed', old_status=old_status, new_status=new_status)
        except Exception:
            pass

        from services.webhook_service import WebhookService
        WebhookService.dispatch_event('release.updated', {
            'release_id': release.id,
            'name': release.name,
            'version': release.version,
            'old_status': old_status,
            'new_status': new_status,
        })

    @classmethod
    def check_and_notify_deadlines(cls):
        """
        Send approaching/overdue deadline & escalation alerts for open issues.
        Respects a 24h cooldown per issue via deadline_alert_sent_at.
        Returns dict with counts of alerts created.
        """
        from datetime import timedelta
        from models.issue import Issue

        now = datetime.now(timezone.utc).replace(tzinfo=None)
        today = now.date()
        cooldown_cutoff = now - timedelta(hours=24)

        candidates = Issue.query.filter(
            Issue.is_archived.is_(False),
            Issue.due_date.isnot(None),
            Issue.due_date <= today + timedelta(days=2),
            Issue.status.in_(Issue.OPEN_STATUSES),
        ).all()

        overdue_count = 0
        approaching_count = 0
        admins = User.query.filter_by(role=User.ROLE_ADMIN, is_active=True).all()

        for issue in candidates:
            if issue.deadline_alert_sent_at and issue.deadline_alert_sent_at > cooldown_cutoff:
                continue
            delta = (issue.due_date - today).days
            if delta < 0:
                msg = f'OVERDUE ({abs(delta)}d): {issue.issue_key} ({issue.title[:50]}) missed its deadline.'
                target_ids = {u.id for u in admins}
                if issue.assignee_id:
                    target_ids.add(issue.assignee_id)
                for uid in target_ids:
                    cls.create_notification(user_id=uid, issue_id=issue.id, n_type=Notification.TYPE_INFO, message=msg)
                overdue_count += 1
            else:
                if issue.assignee_id:
                    when = 'today' if delta == 0 else f'in {delta}d'
                    cls.create_notification(
                        user_id=issue.assignee_id,
                        issue_id=issue.id,
                        n_type=Notification.TYPE_INFO,
                        message=f'Deadline approaching ({when}): {issue.issue_key} ({issue.title[:50]}).',
                    )
                    approaching_count += 1
            issue.deadline_alert_sent_at = now

        db.session.commit()
        return {'overdue_alerts': overdue_count, 'approaching_alerts': approaching_count}
