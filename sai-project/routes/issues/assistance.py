"""Issue resolution assistance context and collaborative comment routes."""

from flask import redirect, url_for, flash, request
from flask_login import login_required, current_user
from extensions import db
from models.comment import Comment
from models.issue import Issue
from models.issue_link import IssueLink, IssueWatcher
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
    """Assemble resolution suggestions, transfer controls, sprints, and releases for issue detail view."""
    from services.workflow_service import WorkflowService
    from services.transfer_service import TransferService

    available_transitions = WorkflowService.get_available_transitions(issue, current_user)
    suggestions = ResolutionAssistant.get_suggestions(issue)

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
    issue_links = IssueLink.query.join(
        Issue, IssueLink.linked_issue_id == Issue.id,
    ).filter(IssueLink.issue_id == issue.id).all()
    incoming_issue_links = IssueLink.query.join(
        Issue, IssueLink.issue_id == Issue.id,
    ).filter(IssueLink.linked_issue_id == issue.id).all()
    watchers = issue.watchers.all()
    is_watching = IssueWatcher.query.filter_by(
        issue_id=issue.id,
        user_id=current_user.id,
    ).first() is not None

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
        'issue_links': issue_links,
        'incoming_issue_links': incoming_issue_links,
        'watchers': watchers,
        'is_watching': is_watching,
        'valid_statuses': Issue.VALID_STATUSES,
        'valid_severities': Issue.VALID_SEVERITIES,
        'valid_priorities': Issue.VALID_PRIORITIES,
        'valid_categories': Issue.VALID_CATEGORIES,
    }


@issues_bp.route('/<key>/comment', methods=['POST'])
@login_required
def add_comment(key):
    """Add a collaborative discussion comment."""
    issue = _issue_or_404(key)

    body = request.form.get('body', '').strip()
    if not body:
        flash('Comment cannot be empty.', 'error')
        return redirect(url_for('issues.view_issue', key=key))

    comment = Comment(
        issue_id=issue.id,
        author_id=current_user.id,
        body=body,
    )
    db.session.add(comment)
    db.session.commit()

    NotificationService.notify_comment_added(issue, comment, current_user)
    flash('Comment added.', 'success')
    return redirect(url_for('issues.view_issue', key=key))
