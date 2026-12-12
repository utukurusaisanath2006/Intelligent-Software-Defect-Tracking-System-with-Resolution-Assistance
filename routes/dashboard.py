"""Role-specific dashboard routes."""

from flask import Blueprint, render_template, redirect, url_for
from flask_login import login_required, current_user
from models.issue import Issue
from models.activity import Activity
from models.project import Project, ProjectMembership
from services.analytics_service import AnalyticsService

dashboard_bp = Blueprint('dashboard', __name__)


@dashboard_bp.route('/')
@login_required
def root():
    """Redirect to role-specific dashboard."""
    return redirect(url_for('dashboard.index'))


@dashboard_bp.route('/dashboard')
@login_required
def index():
    """Render role-specific dashboard based on current user role."""
    if current_user.is_admin:
        return redirect(url_for('admin.overview'))
    elif current_user.is_developer:
        return developer_dashboard()
    else:
        return reporter_dashboard()


def developer_dashboard():
    """Developer focused workspace (shared with /developer/dashboard)."""
    from routes.developer import build_developer_dashboard_context
    ctx = build_developer_dashboard_context()
    return render_template('dashboards/developer.html', **ctx)


def reporter_dashboard():
    """Reporter and QA focused workspace."""

    # Base query: issues reported by the current user
    reported_query = Issue.query.filter_by(reporter_id=current_user.id)

    # 1. Dashboard statistics – use database COUNT queries
    total_reported = reported_query.count()

    open_count = reported_query.filter(
        Issue.status.in_(Issue.OPEN_STATUSES)
    ).count()

    in_progress_count = reported_query.filter(
        Issue.status.in_([
            Issue.STATUS_IN_PROGRESS,
            Issue.STATUS_CODE_REVIEW
        ])
    ).count()

    awaiting_verification_count = reported_query.filter(
        Issue.status == Issue.STATUS_QA_VERIFICATION
    ).count()

    resolved_count = reported_query.filter(
        Issue.status.in_([
            Issue.STATUS_RESOLVED,
            Issue.STATUS_CLOSED
        ])
    ).count()

    # 2. Latest 10 reported issues – all statuses included
    recent_issues = reported_query.order_by(
        Issue.created_at.desc()
    ).limit(10).all()

    # 3. Issues awaiting reporter verification
    awaiting_verification = reported_query.filter(
        Issue.status == Issue.STATUS_QA_VERIFICATION
    ).order_by(Issue.updated_at.desc()).all()

    # 4. Accessible active projects
    if current_user.is_admin:
        projects = Project.query.filter_by(
            status=Project.STATUS_ACTIVE
        ).all()
    else:
        projects = Project.query.join(ProjectMembership).filter(
            ProjectMembership.user_id == current_user.id,
            Project.status == Project.STATUS_ACTIVE
        ).all()

    # 5. Recent activity on user's reported issues
    reported_issue_ids = [
        issue.id for issue in reported_query.with_entities(Issue.id).all()
    ]

    recent_activities = Activity.query.filter(
        Activity.issue_id.in_(reported_issue_ids)
        if reported_issue_ids else False
    ).order_by(
        Activity.created_at.desc()
    ).limit(10).all()

    # 6. Dashboard statistics
    stats = {
        'total_reported': total_reported,
        'open_reported': open_count,
        'in_progress': in_progress_count,
        'awaiting_verification': awaiting_verification_count,
        'resolved_issues': resolved_count,
    }

    return render_template(
        'dashboards/reporter.html',
        stats=stats,
        recent_issues=recent_issues,
        awaiting_verification=awaiting_verification,
        projects=projects,
        recent_activities=recent_activities,
    )
