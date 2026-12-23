"""User account lifecycle helpers.

Removing an account never deletes the users row and never edits the audit log: the
activities table is append-only, enforced by database triggers. The row is kept so
issues, comments and history still point at it, with sign-in and personal details removed.
"""

import secrets

from extensions import db, utcnow
from models.user import User
from models.issue import Issue
from models.activity import Activity
from models.assignment import AssignmentLock, TransferRequest
from models.notification import Notification
from models.issue_link import IssueWatcher
from models.project import ProjectMembership


def anonymise_account(user, display_name=('Deleted', 'User')):
    """Strip sign-in and personal details from an account. Does not commit."""
    user.username = f'deleted_user_{user.id}'
    user.email = User.deleted_email_for(user.id)
    user.first_name, user.last_name = display_name
    user.set_password(secrets.token_urlsafe(32))
    user.gender = user.phone = user.job_title = user.department = user.location = user.bio = ''
    user.totp_secret = None
    user.totp_enabled = False
    user.totp_backup_codes = None
    user.email_verified = False
    user.is_active = False
    user.invalidate_sessions()


def delete_member_account(target_user, actor_user=None):
    """Delete a non-admin member account while keeping issue and audit history.

    Raises ValueError if target_user is an administrator.
    """
    if target_user.is_admin:
        raise ValueError("Administrator accounts cannot be deleted.")

    user_id = target_user.id
    is_self = actor_user is None or actor_user.id == user_id

    try:
        open_ids = [row.id for row in Issue.query.execution_options(
            include_deleted=True
        ).filter(
            Issue.assignee_id == user_id,
            Issue.status.notin_([Issue.STATUS_RESOLVED, Issue.STATUS_CLOSED]),
        ).all()]
        if open_ids:
            AssignmentLock.query.filter(AssignmentLock.issue_id.in_(open_ids)).delete(
                synchronize_session=False
            )
            Issue.query.filter(Issue.id.in_(open_ids)).update(
                {'assignee_id': None}, synchronize_session=False
            )

        pending = TransferRequest.query.filter(
            TransferRequest.status == TransferRequest.STATUS_PENDING,
            (TransferRequest.from_user_id == user_id) | (TransferRequest.to_user_id == user_id),
        ).all()
        for request_ in pending:
            request_.status = TransferRequest.STATUS_CANCELLED
            request_.response_note = 'Cancelled: the account was deleted.'
            request_.decided_at = utcnow()

        Notification.query.filter_by(user_id=user_id).delete(synchronize_session=False)
        IssueWatcher.query.filter_by(user_id=user_id).delete(synchronize_session=False)
        ProjectMembership.query.filter_by(user_id=user_id).delete(synchronize_session=False)

        db.session.add(Activity(
            actor_id=user_id if is_self else actor_user.id,
            event_type=Activity.EVT_USER_UPDATED,
            details=(f"Member #{user_id} deleted their own account" if is_self
                     else f"An administrator deleted the account of member #{user_id}"),
        ))
        anonymise_account(target_user)
        db.session.commit()
    except Exception:
        db.session.rollback()
        raise
