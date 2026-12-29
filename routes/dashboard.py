"""Role-specific dashboard routes."""

from flask import Blueprint, render_template, redirect, url_for, jsonify
from flask_login import login_required, current_user
from models.issue import Issue
from models.activity import Activity
from models.project import Project, ProjectMembership
from services.analytics_service import AnalyticsService
from datetime import datetime, timedelta

dashboard_bp = Blueprint('dashboard', __name__)


@dashboard_bp.route('/')
def root():
    """Show public landing page or redirect authenticated users."""
    if current_user.is_authenticated:
        return redirect(url_for('dashboard.index'))

    return render_template('landing.html')

@dashboard_bp.route('/about')
def about():
    """Display the public About Us page."""
    return render_template('about.html')


@dashboard_bp.route('/api-docs')
@login_required
def api_endpoints_page():
    """List the REST API endpoints under /api/v1, read from the app's routes."""
    from flask import current_app
    from services.api_catalog import api_endpoints, group_of

    groups = {}
    for endpoint in api_endpoints(current_app):
        endpoint['tryable'] = endpoint['method'] == 'GET' and '<' not in endpoint['path']
        groups.setdefault(group_of(endpoint['path']), []).append(endpoint)
    return render_template('api_endpoints.html', groups=groups,
                           total=sum(len(v) for v in groups.values()))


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
    Issue.status.in_([
        Issue.STATUS_REPORTED,
        Issue.STATUS_TRIAGING,
        Issue.STATUS_ASSIGNED,
        Issue.STATUS_REOPENED
    ])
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

    # Priority distribution for reporter's issues
    priority_counts = {
        'critical': reported_query.filter(
            Issue.severity == Issue.SEV_CRITICAL
        ).count(),

        'major': reported_query.filter(
            Issue.severity == Issue.SEV_MAJOR
        ).count(),

        'minor': reported_query.filter(
            Issue.severity == Issue.SEV_MINOR
        ).count(),

        'trivial': reported_query.filter(
            Issue.severity == Issue.SEV_TRIVIAL
        ).count(),
    }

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
        priority_counts=priority_counts
    )

@dashboard_bp.route('/api/reporter/issue-trends', methods=['GET'])
@login_required
def reporter_issue_trends():
    """Return weekly reported and resolved issue trends for the current reporter."""

    today = datetime.utcnow().date()
    start_date = today - timedelta(days=29)

    start_datetime = datetime.combine(
        start_date, datetime.min.time()
    )
    end_datetime = datetime.combine(
        today + timedelta(days=1), datetime.min.time()
    )

    # Five weekly buckets
    labels = []
    reported = [0] * 5
    resolved = [0] * 5

    for week in range(5):
        week_start = start_date + timedelta(days=week * 7)
        week_end = min(
            week_start + timedelta(days=6), today
        )

        labels.append(week_start.strftime('%b %d'))

    # Fetch issues reported by the logged-in reporter
    reported_issues = Issue.query.filter(
        Issue.reporter_id == current_user.id,
        Issue.created_at >= start_datetime,
        Issue.created_at < end_datetime
    ).all()

    # Count reported issues by week
    for issue in reported_issues:
        issue_date = issue.created_at.date()
        week_index = (issue_date - start_date).days // 7

        if 0 <= week_index < 5:
            reported[week_index] += 1

    # Fetch actual resolution events from activity history
    resolution_events = Activity.query.join(
        Issue, Activity.issue_id == Issue.id
    ).filter(
        Issue.reporter_id == current_user.id,
        Activity.event_type == Activity.EVT_STATUS_CHANGED,
        Activity.field_name == 'status',
        Activity.new_value.in_(['resolved', 'closed']),
        Activity.created_at >= start_datetime,
        Activity.created_at < end_datetime
    ).all()

    # Count distinct issues resolved in each week
    resolved_issues_by_week = [set() for _ in range(5)]

    for activity in resolution_events:
        event_date = activity.created_at.date()
        week_index = (event_date - start_date).days // 7

        if 0 <= week_index < 5:
            resolved_issues_by_week[week_index].add(
                activity.issue_id
            )

    resolved = [
        len(issue_ids)
        for issue_ids in resolved_issues_by_week
    ]

    return jsonify({
        'success': True,
        'period': 'last_30_days',
        'labels': labels,
        'reported': reported,
        'resolved': resolved
    })
