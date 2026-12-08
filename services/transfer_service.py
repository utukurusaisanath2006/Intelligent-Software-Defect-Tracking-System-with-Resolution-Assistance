"""Assignment control: developer transfer requests and admin-forced (locked) assignments.

Rules
-----
* Admins can assign anyone at any time. A *forced* assignment also locks the issue.
* While an issue is locked its assignee cannot hand it on: no transfer requests, no
  reassigning. Only an admin can reassign it or remove the lock.
* Developers cannot reassign issues directly. They can take an unassigned issue for
  themselves. Hand-overs work both ways: the current assignee can ask another developer
  in the project to take it over (an *offer*), or another developer can ask the assignee
  to hand it to them (a *claim*). The issue only moves when the other side accepts.
* Any reassignment cancels pending transfer requests for the issue.
"""

from datetime import datetime, timezone

from extensions import db
from models.activity import Activity
from models.assignment import AssignmentLock, TransferRequest
from models.issue import Issue
from models.notification import Notification
from models.project import ProjectMembership
from models.user import User


class AssignmentControlError(Exception):
    """Raised when an assignment action is not allowed; the message is shown to the user."""


class TransferService:

    # ------------------------------------------------------------------ queries
    @staticmethod
    def lock_for(issue):
        return AssignmentLock.query.filter_by(issue_id=issue.id).first()

    @classmethod
    def is_locked(cls, issue):
        return cls.lock_for(issue) is not None

    @staticmethod
    def pending_for(issue):
        return TransferRequest.query.filter_by(
            issue_id=issue.id, status=TransferRequest.STATUS_PENDING
        ).first()

    @staticmethod
    def incoming_for(user):
        """Pending requests waiting for ``user`` to answer, newest first."""
        return TransferRequest.query.filter_by(
            to_user_id=user.id, status=TransferRequest.STATUS_PENDING
        ).order_by(TransferRequest.created_at.desc()).all()

    @staticmethod
    def project_developers(project_id):
        return (
            User.query.join(ProjectMembership, ProjectMembership.user_id == User.id)
            .filter(
                ProjectMembership.project_id == project_id,
                User.role == User.ROLE_DEVELOPER,
                User.is_active.is_(True),
            )
            .order_by(User.first_name, User.last_name)
            .all()
        )

    @classmethod
    def transfer_targets(cls, issue):
        return [u for u in cls.project_developers(issue.project_id) if u.id != issue.assignee_id]

    # ----------------------------------------------------------------- helpers
    @staticmethod
    def _lock_issue(issue_id):
        q = db.session.query(Issue).filter(Issue.id == issue_id)
        if db.engine.dialect.name == 'postgresql':
            q = q.with_for_update()
        return q.first()

    @staticmethod
    def _lock_request(req_id):
        q = db.session.query(TransferRequest).filter(TransferRequest.id == req_id)
        if db.engine.dialect.name == 'postgresql':
            q = q.with_for_update()
        return q.first()

    @staticmethod
    def _log(issue, actor, details, field=None, old=None, new=None):
        db.session.add(Activity(
            issue_id=issue.id,
            project_id=issue.project_id,
            actor_id=actor.id,
            event_type=Activity.EVT_ASSIGNED,
            field_name=field,
            old_value=old,
            new_value=new,
            details=details,
        ))

    @staticmethod
    def _notify(user, issue, message, n_type=Notification.TYPE_INFO):
        db.session.add(Notification(user_id=user.id, issue_id=issue.id, type=n_type, message=message))

    @staticmethod
    def cancel_pending(issue, note):
        for req in TransferRequest.query.filter_by(issue_id=issue.id, status=TransferRequest.STATUS_PENDING):
            req.status = TransferRequest.STATUS_CANCELLED
            req.response_note = note
            req.decided_at = datetime.now(timezone.utc).replace(tzinfo=None)

    @classmethod
    def _reassign(cls, issue, assignee, actor, details):
        from services.issue_service import IssueService
        if assignee is None or assignee.id != issue.assignee_id:
            cls.cancel_pending(issue, 'Cancelled: the issue was reassigned.')
        IssueService.assign_issue(issue, assignee, actor=actor, details=details)

    @classmethod
    def _check_developer(cls, issue, user):
        if not user.is_active or user.role != User.ROLE_DEVELOPER:
            raise AssignmentControlError('Only active developers can be assigned this way.')
        if user not in cls.project_developers(issue.project_id):
            raise AssignmentControlError(f'{user.full_name} is not a developer on this project.')

    # ------------------------------------------------------------ admin actions
    @classmethod
    def admin_assign(cls, issue, assignee, admin):
        """Normal admin (re)assignment. Removes any lock: the new assignee may transfer."""
        if not admin.is_admin:
            raise AssignmentControlError('Only admins can do this.')
        try:
            issue = cls._lock_issue(issue.id) or issue
            lock = cls.lock_for(issue)
            if lock:
                db.session.delete(lock)
            name = assignee.full_name if assignee else 'Unassigned'
            cls._reassign(issue, assignee, admin, f'{admin.full_name} assigned the issue to {name}')
        except Exception:
            db.session.rollback()
            raise

    @classmethod
    def force_assign(cls, issue, assignee, admin, reason=''):
        """Admin assigns and locks: the assignee has to work on it themselves."""
        if not admin.is_admin:
            raise AssignmentControlError('Only admins can force-assign work.')
        if assignee is None:
            raise AssignmentControlError('Choose a developer to force-assign.')
        try:
            issue = cls._lock_issue(issue.id) or issue
            cls._check_developer(issue, assignee)

            reason = (reason or '').strip()
            lock = cls.lock_for(issue)
            if lock:
                lock.locked_by_id = admin.id
                lock.reason = reason
                lock.created_at = datetime.now(timezone.utc).replace(tzinfo=None)
            else:
                db.session.add(AssignmentLock(issue_id=issue.id, locked_by_id=admin.id, reason=reason))

            details = f'{admin.full_name} force-assigned the issue to {assignee.full_name} (locked: no transfers)'
            if reason:
                details += f'. Reason: {reason}'
            cls._reassign(issue, assignee, admin, details)
            if assignee.id != admin.id:
                cls._notify(assignee, issue,
                            f'{admin.full_name} force-assigned {issue.issue_key} to you. It cannot be transferred.',
                            Notification.TYPE_ASSIGNED)
            db.session.commit()
        except Exception:
            db.session.rollback()
            raise

    @classmethod
    def unlock(cls, issue, admin):
        if not admin.is_admin:
            raise AssignmentControlError('Only admins can remove a lock.')
        lock = cls.lock_for(issue)
        if not lock:
            raise AssignmentControlError('This issue is not locked.')
        db.session.delete(lock)
        cls._log(issue, admin, f'{admin.full_name} removed the assignment lock; transfers are allowed again')
        if issue.assignee:
            cls._notify(issue.assignee, issue, f'{issue.issue_key} is no longer locked to you; you can request a transfer.')
        db.session.commit()

    # -------------------------------------------------------- developer actions
    @classmethod
    def take(cls, issue, developer):
        """A developer picks up an unassigned issue for themselves."""
        try:
            issue = cls._lock_issue(issue.id) or issue
            if issue.assignee_id:
                raise AssignmentControlError(
                    'This issue already has an assignee. Ask them to send you a transfer request.')
            cls._check_developer(issue, developer)
            cls._reassign(issue, developer, developer, f'{developer.full_name} picked up the issue')
        except Exception:
            db.session.rollback()
            raise

    @classmethod
    def request_transfer(cls, issue, requester, target, reason):
        if issue.assignee_id != requester.id:
            raise AssignmentControlError('Only the current assignee can request a transfer.')
        lock = cls.lock_for(issue)
        if lock:
            raise AssignmentControlError(
                f'{lock.locked_by.full_name} force-assigned this issue to you, so it cannot be transferred.')
        if not issue.is_open:
            raise AssignmentControlError('Closed or resolved issues cannot be transferred.')
        if target is None or target.id == requester.id:
            raise AssignmentControlError('Choose another developer.')
        cls._check_developer(issue, target)
        reason = (reason or '').strip()
        if not reason:
            raise AssignmentControlError('Give a reason so the other developer knows why.')
        if cls.pending_for(issue):
            raise AssignmentControlError('A transfer request is already pending for this issue.')

        req = TransferRequest(issue_id=issue.id, from_user_id=requester.id, to_user_id=target.id, reason=reason)
        db.session.add(req)
        cls._log(issue, requester, f'{requester.full_name} asked {target.full_name} to take over. Reason: {reason}')
        cls._notify(target, issue,
                    f'{requester.full_name} asked you to take over {issue.issue_key}: {issue.title[:50]}')
        db.session.commit()
        return req

    @classmethod
    def request_handover(cls, issue, requester, reason):
        """A developer asks the current assignee to hand the issue over to them."""
        assignee = issue.assignee
        if assignee is None:
            raise AssignmentControlError('This issue has no assignee; pick it up instead.')
        if assignee.id == requester.id:
            raise AssignmentControlError('This issue is already yours.')
        lock = cls.lock_for(issue)
        if lock:
            raise AssignmentControlError(
                f'{lock.locked_by.full_name} force-assigned this issue to {assignee.full_name}, '
                'so it cannot be handed over.')
        if not issue.is_open:
            raise AssignmentControlError('Closed or resolved issues cannot be transferred.')
        cls._check_developer(issue, requester)
        reason = (reason or '').strip()
        if not reason:
            raise AssignmentControlError(f'Give a reason so {assignee.full_name} knows why.')
        if cls.pending_for(issue):
            raise AssignmentControlError('A transfer request is already pending for this issue.')

        req = TransferRequest(issue_id=issue.id, from_user_id=requester.id, to_user_id=assignee.id,
                              kind=TransferRequest.KIND_CLAIM, reason=reason)
        db.session.add(req)
        cls._log(issue, requester,
                 f'{requester.full_name} asked {assignee.full_name} to hand the issue over. Reason: {reason}')
        cls._notify(assignee, issue,
                    f'{requester.full_name} asked you to hand over {issue.issue_key}: {issue.title[:50]}')
        db.session.commit()
        return req

    @classmethod
    def _get_pending(cls, req):
        if not req.is_pending:
            raise AssignmentControlError(f'This request was already {req.status}.')
        return req

    @classmethod
    def accept(cls, req, user):
        try:
            req = cls._lock_request(req.id) or req
            cls._get_pending(req)
            if user.id != req.to_user_id:
                raise AssignmentControlError('Only the developer it was sent to can accept it.')
            issue = cls._lock_issue(req.issue_id) or req.issue
            if cls.is_locked(issue):
                raise AssignmentControlError('An admin has locked this issue; the transfer can no longer happen.')
            if issue.assignee_id != req.owner_id:
                req.status = TransferRequest.STATUS_CANCELLED
                req.response_note = 'Cancelled: the issue was reassigned before it was accepted.'
                req.decided_at = datetime.now(timezone.utc).replace(tzinfo=None)
                db.session.commit()
                raise AssignmentControlError('The issue changed hands before you accepted, so the request was cancelled.')

            new_owner = req.new_owner
            old_owner = req.to_user if req.is_claim else req.from_user
            req.status = TransferRequest.STATUS_ACCEPTED
            req.decided_at = datetime.now(timezone.utc).replace(tzinfo=None)
            if not req.is_claim:
                # For a claim the new owner hears about it from the normal assignment notice.
                cls._notify(req.from_user, issue, f'{user.full_name} accepted {issue.issue_key}; it is now theirs.')
            from services.issue_service import IssueService
            IssueService.assign_issue(
                issue, new_owner, actor=user,
                details=f'Transfer accepted: {old_owner.full_name} → {new_owner.full_name}. Reason: {req.reason}',
            )
        except AssignmentControlError:
            raise
        except Exception:
            db.session.rollback()
            raise

    @classmethod
    def decline(cls, req, user, note=''):
        cls._get_pending(req)
        if user.id != req.to_user_id:
            raise AssignmentControlError('Only the developer it was sent to can decline it.')
        note = (note or '').strip()
        req.status = TransferRequest.STATUS_DECLINED
        req.response_note = note
        req.decided_at = datetime.now(timezone.utc).replace(tzinfo=None)
        if req.is_claim:
            msg = f'{user.full_name} declined to hand the issue over to {req.from_user.full_name}'
            told = f'{user.full_name} declined to hand over {req.issue.issue_key}'
        else:
            msg = f'{user.full_name} declined the transfer'
            told = f'{user.full_name} declined taking over {req.issue.issue_key}'
        cls._log(req.issue, user, msg + (f'. Note: {note}' if note else ''))
        cls._notify(req.from_user, req.issue, told + (f': {note}' if note else '.'))
        db.session.commit()

    @classmethod
    def cancel(cls, req, user):
        cls._get_pending(req)
        if user.id != req.from_user_id and not user.is_admin:
            raise AssignmentControlError('Only the requester or an admin can cancel it.')
        req.status = TransferRequest.STATUS_CANCELLED
        req.response_note = f'Cancelled by {user.full_name}'
        req.decided_at = datetime.now(timezone.utc).replace(tzinfo=None)
        cls._log(req.issue, user, f'{user.full_name} cancelled the transfer request to {req.to_user.full_name}')
        db.session.commit()
