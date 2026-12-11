"""User account lifecycle helpers."""

from extensions import db
from models.user import User
from models.issue import Issue
from models.comment import Comment
from models.attachment import Attachment
from models.activity import Activity
from models.assignment import AssignmentLock, TransferRequest
from models.notification import Notification
from models.project import ProjectMembership


def _resolve_fallback_user(target_user, actor_user=None):
    """Find an administrator to retain historical issues, comments, and audit logs."""
    if actor_user and actor_user.id != target_user.id:
        return actor_user
    active_admin = (
        User.query.filter(
            User.role == User.ROLE_ADMIN,
            User.is_active.is_(True),
            User.id != target_user.id,
        )
        .order_by(User.id.asc())
        .first()
    )
    if active_admin:
        return active_admin
    return (
        User.query.filter(
            User.role == User.ROLE_ADMIN,
            User.id != target_user.id,
        )
        .order_by(User.id.asc())
        .first()
    )


def delete_member_account(target_user, actor_user=None):
    """Permanently delete a non-admin member account while preserving issue history.

    Raises ValueError if target_user is an administrator or if historical
    records exist without an administrator fallback owner.
    """
    if target_user.is_admin:
        raise ValueError("Administrator accounts cannot be deleted.")

    fallback_user = _resolve_fallback_user(target_user, actor_user=actor_user)
    if not fallback_user:
        has_history = (
            Issue.query.filter_by(reporter_id=target_user.id).first() is not None
            or Comment.query.filter_by(author_id=target_user.id).first() is not None
            or Attachment.query.filter_by(uploader_id=target_user.id).first() is not None
        )
        if has_history:
            raise ValueError(
                "Cannot delete account while no administrator exists to retain issue history."
            )

    username = target_user.username
    is_self = actor_user is None or actor_user.id == target_user.id

    try:
        Issue.query.filter_by(assignee_id=target_user.id).update(
            {'assignee_id': None}, synchronize_session=False
        )
        AssignmentLock.query.filter_by(locked_by_id=target_user.id).delete(
            synchronize_session=False
        )
        TransferRequest.query.filter(
            (TransferRequest.from_user_id == target_user.id)
            | (TransferRequest.to_user_id == target_user.id)
        ).delete(synchronize_session=False)
        Notification.query.filter_by(user_id=target_user.id).delete(
            synchronize_session=False
        )
        ProjectMembership.query.filter_by(user_id=target_user.id).delete(
            synchronize_session=False
        )

        if fallback_user:
            Issue.query.filter_by(reporter_id=target_user.id).update(
                {'reporter_id': fallback_user.id}, synchronize_session=False
            )
            Comment.query.filter_by(author_id=target_user.id).update(
                {'author_id': fallback_user.id}, synchronize_session=False
            )
            Attachment.query.filter_by(uploader_id=target_user.id).update(
                {'uploader_id': fallback_user.id}, synchronize_session=False
            )
            Activity.query.filter_by(actor_id=target_user.id).update(
                {'actor_id': fallback_user.id}, synchronize_session=False
            )
            detail = (
                f"Member {username} deleted their own account"
                if is_self
                else f"Member {username} was deleted by {actor_user.username}"
            )
            db.session.add(
                Activity(
                    actor_id=fallback_user.id,
                    event_type=Activity.EVT_USER_UPDATED,
                    details=detail,
                )
            )
        else:
            Activity.query.filter_by(actor_id=target_user.id).delete(
                synchronize_session=False
            )

        db.session.delete(target_user)
        db.session.commit()
    except Exception:
        db.session.rollback()
        raise
