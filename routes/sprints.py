"""Sprint planning and release tracking routes."""

from datetime import datetime, timedelta, timezone
from flask import Blueprint, render_template, redirect, url_for, flash, request, abort
from flask_login import login_required, current_user
from extensions import db
from models.sprint import Sprint
from models.project import Project, ProjectMembership
from models.issue import Issue
from services.analytics_service import AnalyticsService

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


def _build_burndown_data(sprint, issues):
    """Build daily burn-down chart series and summary counts for a sprint."""
    today = datetime.now().date()
    done_statuses = {Issue.STATUS_RESOLVED, Issue.STATUS_CLOSED}

    total = len(issues)
    resolved = sum(1 for i in issues if i.status in done_statuses)
    remaining = total - resolved

    start = sprint.start_date
    end = sprint.end_date
    dates_estimated = False

    if start and end:
        if end < start:
            end = start
    elif start and not end:
        dates_estimated = True
        end = max(start + timedelta(days=13), today)
    elif end and not start:
        dates_estimated = True
        start = end - timedelta(days=13)
    else:
        dates_estimated = True
        created_dates = [i.created_at.date() for i in issues if i.created_at]
        start = min(created_dates) if created_dates else (today - timedelta(days=6))
        end = max(start + timedelta(days=6), today)

    # Cap extremely long date spans so chart labels remain readable
    if (end - start).days > 180:
        start = end - timedelta(days=180)

    days_left = max(0, (sprint.end_date - today).days) if sprint.end_date else None

    num_days = (end - start).days
    if num_days == 0:
        labels = [f"{start.strftime('%b %d')} (Start)", f"{end.strftime('%b %d')} (End)"]
        ideal = [total, 0]
        actual = [total, remaining] if (start <= today or sprint.status == Sprint.STATUS_COMPLETED) else [None, None]
        today_index = 1 if start == today else None
        range_label = start.strftime('%b %d, %Y')
    else:
        dates = [start + timedelta(days=offset) for offset in range(num_days + 1)]
        labels = [d.strftime('%b %d') for d in dates]
        ideal = [round(total * (1 - idx / num_days), 2) for idx in range(num_days + 1)]

        actual = []
        today_index = None
        for idx, day in enumerate(dates):
            if day == today:
                today_index = idx
            if day > today and sprint.status != Sprint.STATUS_COMPLETED:
                actual.append(None)
                continue
            day_remaining = 0
            for issue in issues:
                created_day = issue.created_at.date() if issue.created_at else None
                if created_day is not None and created_day > day:
                    continue
                is_done = issue.status in done_statuses
                if is_done:
                    resolved_dt = issue.resolved_at or issue.updated_at or issue.created_at
                    resolved_day = resolved_dt.date() if resolved_dt else day
                    if resolved_day <= day:
                        continue
                day_remaining += 1
            actual.append(day_remaining)

        if start.year == end.year:
            range_label = f"{start.strftime('%b %d')} – {end.strftime('%b %d, %Y')}"
        else:
            range_label = f"{start.strftime('%b %d, %Y')} – {end.strftime('%b %d, %Y')}"

    if dates_estimated:
        range_label = f"{range_label} (Estimated)"

    return {
        'labels': labels,
        'ideal': ideal,
        'actual': actual,
        'today_index': today_index,
        'dates_estimated': dates_estimated,
        'range_label': range_label,
        'is_completed': sprint.status == Sprint.STATUS_COMPLETED,
        'summary': {
            'total': total,
            'remaining': remaining,
            'resolved': resolved,
            'days_left': days_left,
        },
    }


@sprints_bp.route('/<int:sprint_id>')
@login_required
def view_sprint(sprint_id):
    """View sprint burn-down chart, grouped issue list, and backlog."""
    sprint = Sprint.query.get_or_404(sprint_id)

    if not current_user.is_admin and not current_user.has_project_access(sprint.project_id):
        abort(403)

    metrics = AnalyticsService.get_sprint_metrics(sprint_id)
    sprint_issues = sprint.issues.order_by(Issue.priority.asc(), Issue.created_at.desc()).all()
    burndown = _build_burndown_data(sprint, sprint_issues)

    # Unique assignees for client-side filter dropdown
    seen_assignees = {}
    has_unassigned = False
    for issue in sprint_issues:
        if issue.assignee:
            seen_assignees[issue.assignee.id] = issue.assignee.full_name
        else:
            has_unassigned = True
    sprint_assignees = [
        {'id': uid, 'name': name}
        for uid, name in sorted(seen_assignees.items(), key=lambda item: item[1].lower())
    ]

    status_options = [
        {'value': s, 'label': s.replace('_', ' ').title()}
        for s in Issue.VALID_STATUSES
    ]

    # Backlog issues in same project not yet assigned to any sprint (ordered by backlog_order)
    backlog_issues = Issue.query.filter_by(
        project_id=sprint.project_id,
        sprint_id=None,
        is_archived=False,
    ).filter(Issue.status.in_(Issue.OPEN_STATUSES)).order_by(
        Issue.backlog_order.asc(), Issue.priority.asc(), Issue.created_at.desc()
    ).all()

    return render_template(
        'sprints/detail.html',
        sprint=sprint,
        metrics=metrics,
        burndown=burndown,
        issues=sprint_issues,
        status_options=status_options,
        severities=Issue.VALID_SEVERITIES,
        sprint_assignees=sprint_assignees,
        has_unassigned=has_unassigned,
        backlog_issues=backlog_issues,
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

    flash(f'Sprint "{name}" created.', 'success')

    return redirect(url_for('sprints.view_sprint', sprint_id=sprint.id))


@sprints_bp.route('/<int:sprint_id>/edit', methods=['POST'])
@login_required
def edit_sprint(sprint_id):
    """Edit sprint name, goal, and start/end dates."""
    sprint = Sprint.query.get_or_404(sprint_id)
    if not current_user.is_admin and not (current_user.is_developer and current_user.has_project_access(sprint.project_id)):
        abort(403)

    name = request.form.get('name', '').strip()
    goal = request.form.get('goal', '').strip()
    start_str = request.form.get('start_date', '').strip()
    end_str = request.form.get('end_date', '').strip()

    if not name or len(name) > 120:
        flash('Sprint name is required (max 120 characters).', 'error')
        return redirect(url_for('sprints.view_sprint', sprint_id=sprint_id))

    start_date = parse_sprint_date(start_str)
    end_date = parse_sprint_date(end_str)
    if (start_str and start_date is None) or (end_str and end_date is None):
        flash('Enter valid sprint dates (YYYY-MM-DD).', 'error')
        return redirect(url_for('sprints.view_sprint', sprint_id=sprint_id))
    if start_date and end_date and end_date < start_date:
        flash('End date cannot be before the start date.', 'error')
        return redirect(url_for('sprints.view_sprint', sprint_id=sprint_id))

    sprint.name = name
    sprint.goal = goal
    sprint.start_date = start_date
    sprint.end_date = end_date
    db.session.commit()
    flash(f'Sprint "{sprint.name}" updated.', 'success')
    return redirect(url_for('sprints.view_sprint', sprint_id=sprint_id))


@sprints_bp.route('/backlog/reorder', methods=['POST'])
@login_required
def reorder_backlog():
    """Persist new drag-reordered backlog ranks for issues in an accessible project."""
    from flask import jsonify
    if not (current_user.is_admin or current_user.is_developer or current_user.is_project_manager):
        return jsonify({'success': False, 'error': 'Forbidden'}), 403
    payload = request.get_json(silent=True) or {}
    raw_ids = payload.get('issue_ids') or []
    if not isinstance(raw_ids, list) or not raw_ids:
        return jsonify({'success': False, 'error': 'issue_ids list required'}), 400
    updated = 0
    for idx, raw_id in enumerate(raw_ids[:200]):
        try:
            iid = int(raw_id)
        except (TypeError, ValueError):
            continue
        issue = db.session.get(Issue, iid)
        if issue and current_user.has_project_access(issue.project_id):
            issue.backlog_order = idx
            updated += 1
    db.session.commit()
    return jsonify({'success': True, 'updated': updated})


@sprints_bp.route('/<int:sprint_id>/remove-issue', methods=['POST'])
@login_required
def remove_issue_from_sprint(sprint_id):
    """Remove an issue from this sprint back to the backlog."""
    sprint = Sprint.query.get_or_404(sprint_id)
    if not current_user.is_admin and not (current_user.is_developer and current_user.has_project_access(sprint.project_id)):
        abort(403)
    issue_id = request.form.get('issue_id', type=int)
    issue = db.session.get(Issue, issue_id) if issue_id else None
    if issue and issue.sprint_id == sprint.id:
        issue.sprint_id = None
        db.session.commit()
        flash(f'Issue {issue.issue_key} removed from sprint and returned to backlog.', 'success')
    else:
        flash('Issue is not assigned to this sprint.', 'error')
    return redirect(url_for('sprints.view_sprint', sprint_id=sprint_id))


@sprints_bp.route('/<int:sprint_id>/report.pdf', methods=['GET'])
@login_required
def export_sprint_pdf(sprint_id):
    """Download a PDF sprint summary report."""
    from flask import Response
    from services.pdf_service import build_sprint_pdf

    sprint = Sprint.query.get_or_404(sprint_id)
    if not current_user.is_admin and not current_user.has_project_access(sprint.project_id):
        abort(403)
    metrics = AnalyticsService.get_sprint_metrics(sprint_id)
    issues = sprint.issues.order_by(Issue.priority.asc(), Issue.created_at.desc()).all()
    pdf_bytes = build_sprint_pdf(sprint, metrics, issues)
    return Response(
        pdf_bytes,
        mimetype='application/pdf',
        headers={'Content-Disposition': f'attachment; filename="sprint_{sprint.id}_report.pdf"'},
    )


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

    if not issue:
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

        flash(
            f'Sprint status updated to {new_status.title()}.',
            'success'
        )

    return redirect(
        url_for('sprints.view_sprint', sprint_id=sprint_id)
    )
