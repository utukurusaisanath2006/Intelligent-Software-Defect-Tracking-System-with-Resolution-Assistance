"""Issue workflow transitions, assignments, locks, transfers, and release mapping routes."""

from flask import redirect, url_for, flash, request, abort
from flask_login import login_required, current_user
from extensions import db
from models.release import Release
from models.user import User
from routes.issues import issues_bp, _issue_or_404, _transfer_request_or_404
from services.workflow_service import WorkflowService
from services.sprint_snapshot_service import SprintSnapshotService


@issues_bp.route('/<key>/transition', methods=['POST'])
@login_required
def transition_issue(key):
    """Execute a workflow status transition."""
    issue = _issue_or_404(key)

    target_status = request.form.get('target_status')
    notes = request.form.get('notes', '').strip()

    success, message = WorkflowService.transition_issue(
        issue=issue,
        new_status=target_status,
        user=current_user,
        notes=notes,
    )

    if success:
        if issue.sprint:
            SprintSnapshotService.take_snapshot(issue.sprint)
        flash(message, 'success')
    else:
        flash(message, 'error')

    return redirect(url_for('issues.view_issue', key=key))


@issues_bp.route('/<key>/assign', methods=['POST'])
@login_required
def assign_issue(key):
    """Assign or reassign an issue."""
    issue = _issue_or_404(key)

    if not current_user.is_admin and not current_user.is_developer:
        abort(403)

    assignee_id = request.form.get('assignee_id', type=int)
    assignee = db.session.get(User, assignee_id) if assignee_id else None

    from services.transfer_service import TransferService, AssignmentControlError
    try:
        if current_user.is_admin:
            if assignee is not None and (
                not assignee.is_active
                or assignee.is_deleted
                or not assignee.has_project_access(issue.project_id)
            ):
                raise AssignmentControlError(
                    'Selected assignee must be an active member with access to this project.'
                )
            TransferService.admin_assign(issue, assignee, current_user)
        elif assignee is not None and assignee.id == current_user.id:
            TransferService.take(issue, current_user)
        else:
            raise AssignmentControlError(
                'Developers cannot reassign issues directly. The assignee can send a transfer request instead.')
    except AssignmentControlError as e:
        flash(str(e), 'error')
        return redirect(url_for('issues.view_issue', key=key))

    flash(f'Issue assigned to {assignee.full_name if assignee else "Unassigned"}.', 'success')
    return redirect(url_for('issues.view_issue', key=key))


@issues_bp.route('/<key>/force-assign', methods=['POST'])
@login_required
def force_assign(key):
    """Admin: assign and lock, so the developer has to work on it themselves."""
    issue = _issue_or_404(key)
    if not current_user.is_admin:
        abort(403)
    from services.transfer_service import TransferService, AssignmentControlError
    assignee_id = request.form.get('assignee_id', type=int)
    assignee = db.session.get(User, assignee_id) if assignee_id else None
    try:
        TransferService.force_assign(issue, assignee, current_user, request.form.get('reason', ''))
        flash(f'{issue.issue_key} force-assigned to {assignee.full_name}. They cannot transfer it.', 'success')
    except AssignmentControlError as e:
        flash(str(e), 'error')
    return redirect(url_for('issues.view_issue', key=key))


@issues_bp.route('/<key>/unlock', methods=['POST'])
@login_required
def unlock_assignment(key):
    """Admin: remove the assignment lock."""
    issue = _issue_or_404(key)
    if not current_user.is_admin:
        abort(403)
    from services.transfer_service import TransferService, AssignmentControlError
    try:
        TransferService.unlock(issue, current_user)
        flash('Assignment lock removed.', 'success')
    except AssignmentControlError as e:
        flash(str(e), 'error')
    return redirect(url_for('issues.view_issue', key=key))


@issues_bp.route('/<key>/transfer', methods=['POST'])
@login_required
def request_transfer(key):
    """Assignee asks another developer to take the issue over."""
    issue = _issue_or_404(key)
    from services.transfer_service import TransferService, AssignmentControlError
    target_id = request.form.get('to_user_id', type=int)
    target = db.session.get(User, target_id) if target_id else None
    try:
        TransferService.request_transfer(issue, current_user, target, request.form.get('reason', ''))
        flash(f'Transfer request sent to {target.full_name}.', 'success')
    except AssignmentControlError as e:
        flash(str(e), 'error')
    return redirect(url_for('issues.view_issue', key=key))


@issues_bp.route('/<key>/request-handover', methods=['POST'])
@login_required
def request_handover(key):
    """A developer asks the current assignee to hand the issue over to them."""
    issue = _issue_or_404(key)
    from services.transfer_service import TransferService, AssignmentControlError
    try:
        TransferService.request_handover(issue, current_user, request.form.get('reason', ''))
        flash(f'Request sent to {issue.assignee.full_name}.', 'success')
    except AssignmentControlError as e:
        flash(str(e), 'error')
    return redirect(url_for('issues.view_issue', key=key))


@issues_bp.route('/<key>/transfer/<int:req_id>/<action>', methods=['POST'])
@login_required
def respond_transfer(key, req_id, action):
    """Accept, decline or cancel a transfer request."""
    issue = _issue_or_404(key)
    req = _transfer_request_or_404(issue, req_id)
    from services.transfer_service import TransferService, AssignmentControlError
    try:
        if action == 'accept':
            TransferService.accept(req, current_user)
            if req.is_claim:
                flash(f'{issue.issue_key} handed over to {req.from_user.full_name}.', 'success')
            else:
                flash(f'You now own {issue.issue_key}.', 'success')
        elif action == 'decline':
            TransferService.decline(req, current_user, request.form.get('note', ''))
            flash('Transfer declined.', 'success')
        elif action == 'cancel':
            TransferService.cancel(req, current_user)
            flash('Transfer request cancelled.', 'success')
        else:
            abort(404)
    except AssignmentControlError as e:
        flash(str(e), 'error')
    return redirect(url_for('issues.view_issue', key=key))


@issues_bp.route('/<key>/assign-release', methods=['POST'])
@login_required
def assign_release(key):
    """Assign or unassign an issue to/from a release."""
    issue = _issue_or_404(key)

    if not current_user.is_admin and not current_user.is_developer:
        abort(403)

    release_id = request.form.get('release_id', type=int)
    if release_id:
        release = db.session.get(Release, release_id)
        if release and release.project_id == issue.project_id:
            issue.release_id = release.id
            db.session.commit()
            flash(f'Issue assigned to release {release.name}.', 'success')
        else:
            flash('Invalid release selected.', 'error')
    else:
        issue.release_id = None
        db.session.commit()
        flash('Issue removed from release.', 'success')

    return redirect(url_for('issues.view_issue', key=key))
