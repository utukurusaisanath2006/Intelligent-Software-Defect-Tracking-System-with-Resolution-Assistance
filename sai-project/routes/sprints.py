"""Sprint planning and release tracking routes."""

from datetime import datetime
from flask import Blueprint, render_template, redirect, url_for, flash, request, abort
from flask_login import login_required, current_user
from extensions import db
from models.sprint import Sprint
from models.project import Project, ProjectMembership
from models.issue import Issue
from services.analytics_service import AnalyticsService
from services.sprint_snapshot_service import SprintSnapshotService

sprints_bp = Blueprint('sprints', __name__)

def parse_sprint_date(date_value):
    """Safely parse sprint dates."""
    if not date_value:
        return None

    try:
        return datetime.strptime(date_value, '%Y-%m-%d').date()
    except ValueError:
        return None


@sprints_bp.route('/')
@login_required
def list_sprints():
    """List sprints for accessible projects."""
    if current_user.is_admin:
        projects = Project.query.filter_by(status=Project.STATUS_ACTIVE).all()
        sprints = Sprint.query.order_by(Sprint.created_at.desc()).all()
    else:
        projects = Project.query.join(ProjectMembership).filter(
            ProjectMembership.user_id == current_user.id
        ).all()
        project_ids = [p.id for p in projects]
        sprints = Sprint.query.filter(Sprint.project_id.in_(project_ids)).order_by(Sprint.created_at.desc()).all()

    return render_template(
        'sprints/list.html',
        sprints=sprints,
        projects=projects,
    )


@sprints_bp.route('/<int:sprint_id>')
@login_required
def view_sprint(sprint_id):
    """View sprint board, issue backlog, and velocity metrics."""
    sprint = Sprint.query.get_or_404(sprint_id)

    if not current_user.is_admin and not current_user.has_project_access(sprint.project_id):
        abort(403)

    SprintSnapshotService.take_snapshot(sprint)
    metrics = AnalyticsService.get_sprint_metrics(sprint_id)
    sprint_issues = sprint.issues.order_by(Issue.priority.asc(), Issue.created_at.desc()).all()
    burndown = SprintSnapshotService.get_burndown(sprint)

    # Backlog issues in same project not yet assigned to any sprint
    backlog_issues = Issue.query.filter_by(
        project_id=sprint.project_id,
        sprint_id=None
    ).filter(Issue.status.in_(Issue.OPEN_STATUSES)).all()

    return render_template(
        'sprints/detail.html',
        sprint=sprint,
        metrics=metrics,
        issues=sprint_issues,
        backlog_issues=backlog_issues,
        burndown=burndown,
    )


@sprints_bp.route('/new', methods=['POST'])
@login_required
def create_sprint():
    """Create a new sprint with input validation."""

    if not current_user.is_admin and not current_user.is_developer:
        abort(403)

    project_id = request.form.get('project_id', type=int)
    name = request.form.get('name', '').strip()
    goal = request.form.get('goal', '').strip()

    start_date_str = request.form.get('start_date', '').strip()
    end_date_str = request.form.get('end_date', '').strip()

    if not name or not project_id:
        flash('Sprint name and project are required.', 'error')
        return redirect(url_for('sprints.list_sprints'))

    try:
        start_date = datetime.strptime(start_date_str, '%Y-%m-%d').date() if start_date_str else None
        end_date = datetime.strptime(end_date_str, '%Y-%m-%d').date() if end_date_str else None
    except ValueError:
        flash('Enter valid sprint dates.', 'error')
        return redirect(url_for('sprints.list_sprints'))

    if start_date and end_date and end_date < start_date:
        flash('End date cannot be before the start date.', 'error')
        return redirect(url_for('sprints.list_sprints'))

    # Verify project access
    if not current_user.has_project_access(project_id):
        abort(403)

    project = db.session.get(Project, project_id)

    if not project:
        flash('Selected project does not exist.', 'error')
        return redirect(url_for('sprints.list_sprints'))

    if project.status != Project.STATUS_ACTIVE:
        flash('Cannot create a sprint for an inactive project.', 'error')
        return redirect(url_for('sprints.list_sprints'))

    if len(name) > 120:
        flash('Sprint name cannot exceed 120 characters.', 'error')
        return redirect(url_for('sprints.list_sprints'))

    # Safely validate dates
    start_date = parse_sprint_date(start_date_str)
    end_date = parse_sprint_date(end_date_str)

    if start_date_str and start_date is None:
        flash('Invalid sprint start date.', 'error')
        return redirect(url_for('sprints.list_sprints'))

    if end_date_str and end_date is None:
        flash('Invalid sprint end date.', 'error')
        return redirect(url_for('sprints.list_sprints'))

    if start_date and end_date and end_date < start_date:
        flash('Sprint end date cannot be before start date.', 'error')
        return redirect(url_for('sprints.list_sprints'))

    # Preserve existing sprint creation behavior
    sprint = Sprint(
        name=name,
        project_id=project_id,
        goal=goal,
        start_date=start_date,
        end_date=end_date,
        status=Sprint.STATUS_PLANNING,
    )

    db.session.add(sprint)
    db.session.commit()
    SprintSnapshotService.take_snapshot(sprint)

    flash(f'Sprint "{name}" created.', 'success')

    return redirect(url_for('sprints.view_sprint', sprint_id=sprint.id))


@sprints_bp.route('/<int:sprint_id>/delete', methods=['POST'])
@login_required
def delete_sprint(sprint_id):
    """Delete a sprint (admin only). Its issues are kept and go back to the backlog."""
    if not current_user.is_admin:
        abort(403)
    sprint = Sprint.query.get_or_404(sprint_id)
    name = sprint.name

    Issue.query.filter_by(sprint_id=sprint.id).update({'sprint_id': None})
    db.session.delete(sprint)
    db.session.commit()

    flash(f'Sprint "{name}" was deleted. Its issues are back in the backlog.', 'success')
    return redirect(url_for('sprints.list_sprints'))


@sprints_bp.route('/<int:sprint_id>/add-issue', methods=['POST'])
@login_required
def add_issue_to_sprint(sprint_id):
    """Add backlog issue to sprint with validation."""

    sprint = Sprint.query.get_or_404(sprint_id)

    if not current_user.is_admin and not current_user.has_project_access(sprint.project_id):
        abort(403)

    # Prevent adding issues to completed sprints
    if sprint.status == Sprint.STATUS_COMPLETED:
        flash('Cannot add issues to a completed sprint.', 'error')
        return redirect(url_for('sprints.view_sprint', sprint_id=sprint_id))

    issue_id = request.form.get('issue_id', type=int)
    issue = db.session.get(Issue, issue_id) if issue_id else None

    if not issue or issue.is_deleted:
        flash('Invalid issue selection.', 'error')

    elif issue.project_id != sprint.project_id:
        flash('Issue must belong to the same project.', 'error')

    elif issue.sprint_id is not None:
        flash('Issue is already assigned to a sprint.', 'error')

    elif issue.status not in Issue.OPEN_STATUSES:
        flash('Only open issues can be added to a sprint.', 'error')

    else:
        issue.sprint_id = sprint.id
        db.session.commit()
        SprintSnapshotService.take_snapshot(sprint)
        flash(f'Issue {issue.issue_key} added to sprint.', 'success')


    return redirect(url_for('sprints.view_sprint', sprint_id=sprint_id))

@sprints_bp.route('/<int:sprint_id>/status', methods=['POST'])
@login_required
def update_sprint_status(sprint_id):
    """Change sprint status (planning -> active -> completed)."""

    sprint = Sprint.query.get_or_404(sprint_id)

    if not current_user.is_admin and not current_user.is_developer:
        abort(403)

    new_status = request.form.get('status')

    # Define allowed status transitions
    allowed_transitions = {
        Sprint.STATUS_PLANNING: Sprint.STATUS_ACTIVE,
        Sprint.STATUS_ACTIVE: Sprint.STATUS_COMPLETED,
    }

    # Validate requested status
    if new_status not in Sprint.VALID_STATUSES:
        flash('Invalid sprint status.', 'error')

    elif new_status == sprint.status:
        flash('Sprint is already in this status.', 'info')

    elif allowed_transitions.get(sprint.status) != new_status:
        flash(
            f'Cannot change sprint from {sprint.status.title()} '
            f'to {new_status.title()}.',
            'error'
        )

    else:
        sprint.status = new_status
        db.session.commit()
        SprintSnapshotService.take_snapshot(sprint)

        flash(
            f'Sprint status updated to {new_status.title()}.',
            'success'
        )

    return redirect(
        url_for('sprints.view_sprint', sprint_id=sprint_id)
    )
