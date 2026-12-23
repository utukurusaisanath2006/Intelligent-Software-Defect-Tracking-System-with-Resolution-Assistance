"""Dedicated developer workspace routes and dashboard."""

from flask import Blueprint, render_template, request, abort, current_app
from flask_login import login_required, current_user
from sqlalchemy import or_
from models.issue import Issue
from models.activity import Activity
from models.project import Project, ProjectMembership
from services.issue_service import IssueService
from services.resolution_assistant import ResolutionAssistant

developer_bp = Blueprint('developer', __name__)


@developer_bp.before_request
@login_required
def require_developer_access():
    """Allow developers (and admins inspecting developer view); block reporters."""
    if not current_user.is_developer and not current_user.is_admin:
        abort(403)


def build_developer_dashboard_context():
    """Assemble metrics, filtered work queue, priority queue, and resolution assistance."""
    page = request.args.get('page', 1, type=int)
    per_page = min(current_app.config.get('ITEMS_PER_PAGE', 20), 15)
    sort_by = request.args.get('sort_by', 'created_at')
    sort_dir = request.args.get('sort_dir', 'desc')

    filters = {
        'project_id': request.args.get('project_id'),
        'status': request.args.get('status'),
        'severity': request.args.get('severity'),
        'priority': request.args.get('priority'),
        'assignee_id': current_user.id,
        'search': request.args.get('q', '').strip(),
    }

    work_queue_pagination = IssueService.get_issues(
        filters=filters,
        page=page,
        per_page=per_page,
        sort_by=sort_by,
        sort_dir=sort_dir,
        user=current_user,
    )

    assigned_query = Issue.query.filter_by(assignee_id=current_user.id)
    all_assigned = assigned_query.all()

    assigned_open = assigned_query.filter(
        Issue.status.in_(Issue.OPEN_STATUSES)
    ).order_by(Issue.priority.asc(), Issue.created_at.desc()).all()
    in_progress = [i for i in all_assigned if i.status == Issue.STATUS_IN_PROGRESS]
    critical_assigned = [
        i for i in all_assigned
        if i.severity == Issue.SEV_CRITICAL and i.status in Issue.OPEN_STATUSES
    ]
    awaiting_qa = [i for i in all_assigned if i.status == Issue.STATUS_QA_VERIFICATION]
    recently_resolved = assigned_query.filter(
        Issue.status.in_([Issue.STATUS_RESOLVED, Issue.STATUS_CLOSED])
    ).order_by(Issue.resolved_at.desc()).limit(5).all()

    # Priority queue (urgent & high open assigned issues)
    priority_queue = [
        i for i in assigned_open
        if i.priority in (Issue.PRI_URGENT, Issue.PRI_HIGH)
    ][:6]

    # Workload breakdown by status
    status_counts = {}
    for item in all_assigned:
        status_counts[item.status] = status_counts.get(item.status, 0) + 1

    # Accessible projects and unassigned open issues in those projects
    if current_user.is_admin:
        projects = Project.query.filter_by(status=Project.STATUS_ACTIVE).all()
    else:
        projects = Project.query.join(ProjectMembership).filter(
            ProjectMembership.user_id == current_user.id,
            Project.status == Project.STATUS_ACTIVE,
        ).all()

    project_ids = [p.id for p in projects]
    unassigned_issues = Issue.query.filter(
        Issue.project_id.in_(project_ids),
        Issue.assignee_id.is_(None),
        Issue.status.in_(Issue.OPEN_STATUSES),
    ).order_by(Issue.created_at.desc()).limit(10).all() if project_ids else []

    recently_updated = Issue.query.filter(
        Issue.project_id.in_(project_ids),
        or_(Issue.assignee_id == current_user.id, Issue.assignee_id.is_(None)),
    ).order_by(Issue.updated_at.desc()).limit(5).all() if project_ids else []

    # Resolution suggestions for the highest-priority open assigned issue
    focus_issue = priority_queue[0] if priority_queue else (assigned_open[0] if assigned_open else None)
    focus_suggestions = ResolutionAssistant.get_suggestions(focus_issue) if focus_issue else None

    assigned_issue_ids = [i.id for i in all_assigned]
    recent_activities = Activity.query.filter(
        Activity.issue_id.in_(assigned_issue_ids)
    ).order_by(Activity.created_at.desc()).limit(10).all() if assigned_issue_ids else []

    stats = {
        'assigned_open': len(assigned_open),
        'in_progress': len(in_progress),
        'critical': len(critical_assigned),
        'awaiting_qa': len(awaiting_qa),
        'resolved_count': len(recently_resolved),
    }

    return {
        'stats': stats,
        'work_queue': work_queue_pagination.items,
        'pagination': work_queue_pagination,
        'filters': filters,
        'sort_by': sort_by,
        'sort_dir': sort_dir,
        'priority_queue': priority_queue,
        'status_counts': status_counts,
        'unassigned_issues': unassigned_issues,
        'recently_updated': recently_updated,
        'focus_issue': focus_issue,
        'focus_suggestions': focus_suggestions,
        'projects': projects,
        'in_progress_issues': in_progress,
        'critical_issues': critical_assigned,
        'awaiting_qa_issues': awaiting_qa,
        'recent_activities': recent_activities,
        'valid_statuses': Issue.VALID_STATUSES,
        'valid_severities': Issue.VALID_SEVERITIES,
        'valid_priorities': Issue.VALID_PRIORITIES,
    }


@developer_bp.route('/dashboard')
def dashboard():
    """Dedicated Developer Workspace dashboard."""
    ctx = build_developer_dashboard_context()
    return render_template('dashboards/developer.html', **ctx)
