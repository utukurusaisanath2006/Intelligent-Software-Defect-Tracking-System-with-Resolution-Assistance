"""Issue resolution assistance context and collaborative threaded comment routes."""

from datetime import datetime, timezone
from flask import redirect, url_for, flash, request, abort
from flask_login import login_required, current_user
from extensions import db
from models.comment import Comment
from models.enterprise import ApprovalRequest
from models.features import Label, LABEL_COLOR_KEYS
from models.github_integration import GitHubReference
from models.issue import Issue
from models.project import ProjectMembership
from models.release import Release
from models.sprint import Sprint
from models.user import User
from routes.issues import issues_bp, _issue_or_404
from services.notification_service import NotificationService
from services.resolution_assistant import ResolutionAssistant
from services import history_service
from services.assignment_service import AssignmentService


def build_issue_detail_context(issue):
    """Assemble resolution suggestions, comments, labels, GitHub links, sprints, and releases."""
    from services.workflow_service import WorkflowService
    from services.transfer_service import TransferService

    available_transitions = WorkflowService.get_available_transitions(issue, current_user)
    # Resolution assistance is for the people who fix tickets, not for reporters.
    suggestions = None if current_user.is_reporter else ResolutionAssistant.get_suggestions(issue)

    assignable_users = User.query.join(ProjectMembership).filter(
        ProjectMembership.project_id == issue.project_id,
        User.role.in_(['developer', 'admin']),
        User.is_active == True,
    ).order_by(User.first_name.asc()).all()

    similar_solved = [] if current_user.is_reporter else history_service.solved_matches(issue)
    solver_verdicts = history_service.verdicts(
        issue, similar_solved, AssignmentService.rank(issue)) if similar_solved else []

    sprints = Sprint.query.filter_by(
        project_id=issue.project_id,
        status=Sprint.STATUS_ACTIVE,
    ).all()

    releases = Release.query.filter_by(
        project_id=issue.project_id,
    ).order_by(Release.created_at.desc()).all()

    project_labels = Label.query.filter(
        db.or_(Label.project_id.is_(None), Label.project_id == issue.project_id)
    ).order_by(Label.name.asc()).all()

    github_refs = GitHubReference.query.filter_by(issue_id=issue.id).order_by(
        GitHubReference.updated_at.desc()
    ).all()

    top_level_comments = Comment.query.filter(
        Comment.issue_id == issue.id,
        Comment.parent_id.is_(None),
    ).order_by(Comment.created_at.asc()).all()

    merge_candidates = Issue.query.filter(
        Issue.project_id == issue.project_id,
        Issue.id != issue.id,
        Issue.merged_into_id.is_(None),
        Issue.is_archived.is_(False),
    ).order_by(Issue.created_at.desc()).limit(50).all()

    parent_candidates = Issue.query.filter(
        Issue.project_id == issue.project_id,
        Issue.id != issue.id,
        Issue.is_archived.is_(False),
    ).order_by(Issue.created_at.desc()).limit(50).all()

    approvals = ApprovalRequest.query.filter_by(issue_id=issue.id).order_by(
        ApprovalRequest.created_at.desc()
    ).all()

    reviewers = User.query.join(ProjectMembership).filter(
        ProjectMembership.project_id == issue.project_id,
        User.role.in_(['admin', 'project_manager', 'qa_engineer']),
        User.is_active == True,
    ).order_by(User.first_name.asc()).all()

    return {
        'issue': issue,
        'available_transitions': available_transitions,
        'suggestions': suggestions,
        'similarity_index': similar_solved,
        'solver_verdicts': solver_verdicts,
        'assignable_users': assignable_users,
        'assignment_lock': TransferService.lock_for(issue),
        'pending_transfer': TransferService.pending_for(issue),
        'transfer_targets': TransferService.transfer_targets(issue),
        'project_developers': TransferService.project_developers(issue.project_id),
        'sprints': sprints,
        'releases': releases,
        'project_labels': project_labels,
        'label_colors': LABEL_COLOR_KEYS,
        'github_refs': github_refs,
        'top_level_comments': top_level_comments,
        'merge_candidates': merge_candidates,
        'parent_candidates': parent_candidates,
        'approvals': approvals,
        'approval_types': ApprovalRequest.VALID_TYPES,
        'approval_reviewers': reviewers,
        'can_approve': current_user.has_permission('approve_issues'),
        'valid_statuses': Issue.VALID_STATUSES,
        'valid_severities': Issue.VALID_SEVERITIES,
        'valid_priorities': Issue.VALID_PRIORITIES,
        'valid_categories': Issue.VALID_CATEGORIES,
    }


@issues_bp.route('/<key>/comment', methods=['POST'])
@login_required
def add_comment(key):
    """Add a collaborative discussion comment (or reply when parent_id is supplied)."""
    issue = _issue_or_404(key)

    body = request.form.get('body', '').strip()
    if not body:
        flash('Comment cannot be empty.', 'error')
        return redirect(url_for('issues.view_issue', key=key))

    parent_id = request.form.get('parent_id', type=int)
    valid_parent_id = None
    if parent_id:
        parent = Comment.query.filter_by(id=parent_id, issue_id=issue.id).first()
        if not parent:
            flash('Parent comment not found.', 'error')
            return redirect(url_for('issues.view_issue', key=key))
        valid_parent_id = parent.id

    comment = Comment(
        issue_id=issue.id,
        author_id=current_user.id,
        parent_id=valid_parent_id,
        body=body,
    )
    db.session.add(comment)
    db.session.commit()

    NotificationService.notify_comment_added(issue, comment, current_user)
    flash('Reply posted.' if valid_parent_id else 'Comment added.', 'success')
    return redirect(url_for('issues.view_issue', key=key))


@issues_bp.route('/<key>/comments/<int:comment_id>/edit', methods=['POST'])
@login_required
def edit_comment(key, comment_id):
    """Edit an existing comment (author or admin only)."""
    issue = _issue_or_404(key)
    comment = Comment.query.filter_by(id=comment_id, issue_id=issue.id).first_or_404()
    if comment.is_deleted:
        flash('Deleted comments cannot be edited.', 'error')
        return redirect(url_for('issues.view_issue', key=key))
    if not (current_user.is_admin or comment.author_id == current_user.id):
        abort(403)
    new_body = request.form.get('body', '').strip()
    if not new_body:
        flash('Comment body cannot be empty.', 'error')
        return redirect(url_for('issues.view_issue', key=key))
    comment.body = new_body
    comment.edited_at = datetime.now(timezone.utc).replace(tzinfo=None)
    db.session.commit()
    flash('Comment updated.', 'success')
    return redirect(url_for('issues.view_issue', key=key))


@issues_bp.route('/<key>/comments/<int:comment_id>/delete', methods=['POST'])
@login_required
def delete_comment(key, comment_id):
    """Soft-delete a comment (preserves reply threading; author or admin only)."""
    issue = _issue_or_404(key)
    comment = Comment.query.filter_by(id=comment_id, issue_id=issue.id).first_or_404()
    if not (current_user.is_admin or comment.author_id == current_user.id):
        abort(403)
    comment.is_deleted = True
    comment.body = ''
    comment.edited_at = datetime.now(timezone.utc).replace(tzinfo=None)
    db.session.commit()
    flash('Comment deleted.', 'success')
    return redirect(url_for('issues.view_issue', key=key))


@issues_bp.route('/<key>/approvals', methods=['POST'])
@login_required
def request_approval(key):
    """Create a formal approval gate request on an issue."""
    from models.activity import Activity
    issue = _issue_or_404(key)
    req_type = request.form.get('request_type', ApprovalRequest.TYPE_RESOLUTION).strip()
    if req_type not in ApprovalRequest.VALID_TYPES:
        req_type = ApprovalRequest.TYPE_RESOLUTION
    summary = request.form.get('summary', '').strip()[:300]
    reviewer_id = request.form.get('reviewer_id', type=int)
    reviewer = db.session.get(User, reviewer_id) if reviewer_id else None
    if reviewer and not reviewer.has_project_access(issue.project_id):
        reviewer = None

    ar = ApprovalRequest(
        issue_id=issue.id,
        requested_by=current_user.id,
        reviewer_id=reviewer.id if reviewer else None,
        request_type=req_type,
        status=ApprovalRequest.STATUS_PENDING,
        summary=summary or f'{req_type.replace("_", " ").title()} requested for {issue.issue_key}',
    )
    db.session.add(ar)
    db.session.add(Activity(
        issue_id=issue.id,
        project_id=issue.project_id,
        actor_id=current_user.id,
        event_type=Activity.EVT_UPDATED,
        field_name='approval_requested',
        new_value=req_type,
        details=ar.summary,
    ))
    if reviewer and reviewer.id != current_user.id:
        NotificationService.create_notification(
            user_id=reviewer.id,
            issue_id=issue.id,
            message=f'Approval requested by {current_user.full_name} on {issue.issue_key}: {ar.type_display}',
        )
    db.session.commit()
    flash('Approval request submitted.', 'success')
    return redirect(url_for('issues.view_issue', key=key))


@issues_bp.route('/<key>/approvals/<int:req_id>/<decision>', methods=['POST'])
@login_required
def decide_approval(key, req_id, decision):
    """Approve or reject a pending formal approval request."""
    from models.activity import Activity
    if decision not in ('approve', 'reject'):
        abort(400)
    issue = _issue_or_404(key)
    ar = ApprovalRequest.query.filter_by(id=req_id, issue_id=issue.id).first_or_404()
    if ar.status != ApprovalRequest.STATUS_PENDING:
        flash('This approval request has already been decided.', 'info')
        return redirect(url_for('issues.view_issue', key=key))

    allowed = (
        current_user.is_admin
        or current_user.has_permission('approve_issues')
        or (ar.reviewer_id is not None and ar.reviewer_id == current_user.id)
    )
    if not allowed:
        abort(403)

    note = request.form.get('decision_note', '').strip()
    ar.status = ApprovalRequest.STATUS_APPROVED if decision == 'approve' else ApprovalRequest.STATUS_REJECTED
    ar.reviewer_id = current_user.id
    ar.decision_note = note
    ar.decided_at = datetime.now(timezone.utc).replace(tzinfo=None)

    db.session.add(Activity(
        issue_id=issue.id,
        project_id=issue.project_id,
        actor_id=current_user.id,
        event_type=Activity.EVT_UPDATED,
        field_name='approval_decision',
        new_value=ar.status,
        details=f'{ar.type_display} {ar.status} by {current_user.full_name}' + (f': {note[:120]}' if note else ''),
    ))
    if ar.requested_by and ar.requested_by != current_user.id:
        NotificationService.create_notification(
            user_id=ar.requested_by,
            issue_id=issue.id,
            message=f'Your {ar.type_display} request on {issue.issue_key} was {ar.status} by {current_user.full_name}.',
        )
    db.session.commit()
    flash(f'Approval request {ar.status}.', 'success')
    return redirect(url_for('issues.view_issue', key=key))
