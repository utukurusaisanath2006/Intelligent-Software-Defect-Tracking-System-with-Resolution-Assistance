"""REST API v1 endpoints for asynchronous interactions, search, and analytics."""

from flask import Blueprint, jsonify, request, abort
from flask_login import login_required, current_user
from extensions import db, limiter
from models.issue import Issue
from models.activity import Activity
from models.comment import Comment
from models.project import Project
from models.notification import Notification
from services.issue_service import IssueService
from services.workflow_service import WorkflowService
from services.classification_service import ClassificationService
from services.resolution_assistant import ResolutionAssistant
from services.analytics_service import AnalyticsService
from services.notification_service import NotificationService
from services import guide_service

api_bp = Blueprint('api', __name__)
limiter.limit("60 per minute")(api_bp)
def _get_analytics_scope():
    """
    Determine which projects the current user
    is authorized to access for analytics.
    """

    raw_project_id = request.args.get('project_id')

    # Explicit project selection
    if raw_project_id not in (None, ''):

        try:
            project_id = int(raw_project_id)

        except (TypeError, ValueError):
            return None, (
                jsonify({
                    'success': False,
                    'error': 'project_id must be an integer'
                }), 400
            )

        if project_id <= 0:
            return None, (
                jsonify({
                    'success': False,
                    'error': 'project_id must be positive'
                }), 400
            )

        project = db.session.get(Project, project_id)

        if not project:
            return None, (
                jsonify({
                    'success': False,
                    'error': 'Project not found'
                }), 404
            )

        if not current_user.has_project_access(project_id):
            return None, (
                jsonify({
                    'success': False,
                    'error': 'Forbidden'
                }), 403
            )

        return {
            'project_id': project_id,
            'project_ids': None
        }, None

    # Admin can access all projects
    if current_user.is_admin:
        return {
            'project_id': None,
            'project_ids': None
        }, None

    # Other users can access only their memberships
    accessible_ids = [
        membership.project_id
        for membership in current_user.memberships.all()
    ]

    return {
        'project_id': None,
        'project_ids': accessible_ids
    }, None


@api_bp.route('/issues', methods=['GET'])
@login_required
def get_issues():
    """Retrieve paginated issue list in JSON format."""
    page = max(1, request.args.get('page', 1, type=int) or 1)
    per_page = max(1, min(request.args.get('per_page', 20, type=int) or 20, 100))

    filters = {
        'project_id': request.args.get('project_id'),
        'status': request.args.get('status'),
        'severity': request.args.get('severity'),
        'priority': request.args.get('priority'),
        'search': request.args.get('q'),
    }

    pagination = IssueService.get_issues(
        filters=filters,
        page=page,
        per_page=per_page,
        user=current_user
    )

    return jsonify({
        'success': True,
        'page': pagination.page,
        'total_pages': pagination.pages,
        'total_items': pagination.total,
        'data': [issue.to_dict() for issue in pagination.items],
    })


@api_bp.route('/issues/similar', methods=['POST'])
@login_required
def find_similar_issues_api():
    """Find semantically similar existing issues within the selected project."""
    payload = request.get_json(silent=True) or {}
    if not isinstance(payload, dict):
        return jsonify({'success': False, 'error': 'Invalid JSON payload'}), 400

    project_id = payload.get('project_id')
    title = (payload.get('title') or '').strip()
    description = (payload.get('description') or '').strip()

    if project_id is None or project_id == '' or not title:
        return jsonify({'success': False, 'error': 'project_id and title are required'}), 400

    try:
        project_id = int(project_id)
    except (TypeError, ValueError):
        return jsonify({'success': False, 'error': 'Invalid project_id'}), 400

    if not current_user.has_project_access(project_id):
        return jsonify({'success': False, 'error': 'Forbidden'}), 403

    project = db.session.get(Project, project_id)
    if not project:
        return jsonify({'success': False, 'error': 'Project not found'}), 404

    similar = ResolutionAssistant.find_similar_issues(
        project_id=project_id,
        title=title,
        description=description,
    )

    return jsonify({
        'success': True,
        'similar_issues': similar,
    })


@api_bp.route('/issues/<key>', methods=['GET'])
@login_required
def get_issue(key):
    """Retrieve full issue details by key."""
    issue = IssueService.get_issue_by_key(key)
    if not issue:
        return jsonify({'success': False, 'error': f'Issue {key} not found'}), 404

    if not current_user.has_project_access(issue.project_id):
        return jsonify({'success': False, 'error': 'Forbidden'}), 403

    return jsonify({
        'success': True,
        'data': issue.to_dict(),
        'available_transitions': WorkflowService.get_available_transitions(issue, current_user),
    })

@api_bp.route('/issues/<key>/timeline', methods=['GET'])
@login_required
def get_issue_timeline(key):
    """Return a unified chronological timeline of issue activities and comments."""

    issue = IssueService.get_issue_by_key(key)

    # Validate issue
    if not issue:
        return jsonify({
            'success': False,
            'error': f'Issue {key} not found'
        }), 404

    # Enforce project-level authorization
    if not current_user.has_project_access(issue.project_id):
        return jsonify({
            'success': False,
            'error': 'Forbidden'
        }), 403

    # Validate result limit
    raw_limit = request.args.get('limit', '50')

    try:
        limit = int(raw_limit)
    except (TypeError, ValueError):
        return jsonify({
            'success': False,
            'error': 'limit must be an integer'
        }), 400

    if not 1 <= limit <= 100:
        return jsonify({
            'success': False,
            'error': 'limit must be between 1 and 100'
        }), 400

    # Retrieve issue activity records
    activities = Activity.query.filter_by(
        issue_id=issue.id
    ).order_by(
        Activity.created_at.desc(),
        Activity.id.desc()
    ).limit(limit).all()

    # Retrieve issue comments
    comments = Comment.query.filter_by(
        issue_id=issue.id
    ).order_by(
        Comment.created_at.desc(),
        Comment.id.desc()
    ).limit(limit).all()

    timeline = []

    # Convert activities into timeline entries
    for activity in activities:
        timeline.append({
            'id': activity.id,
            'item_type': 'activity',
            'issue_id': issue.id,
            'actor_id': activity.actor_id,
            'actor_name': (
                activity.actor.full_name if activity.actor else None
            ),
            'event_type': activity.event_type,
            'event_display': activity.event_display,
            'field_name': activity.field_name,
            'old_value': activity.old_value,
            'new_value': activity.new_value,
            'details': activity.details,
            'created_at': activity.created_at.isoformat()
        })

    # Convert comments into timeline entries
    for comment in comments:
        timeline.append({
            'id': comment.id,
            'item_type': 'comment',
            'issue_id': issue.id,
            'actor_id': comment.author_id,
            'actor_name': (
                comment.author.full_name if comment.author else None
            ),
            'event_type': 'commented',
            'event_display': 'Commented',
            'field_name': None,
            'old_value': None,
            'new_value': None,
            'details': comment.body,
            'created_at': comment.created_at.isoformat()
        })

    # Sort both activity and comment entries together
    timeline.sort(
        key=lambda item: item['created_at'],
        reverse=True
    )

    timeline = timeline[:limit]

    return jsonify({
        'success': True,
        'issue_key': issue.issue_key,
        'count': len(timeline),
        'data': timeline
    })


@api_bp.route('/issues/<key>/transition', methods=['POST'])
@login_required
def transition_issue(key):
    """Execute workflow transition via JSON API."""
    issue = IssueService.get_issue_by_key(key)
    if not issue:
        return jsonify({'success': False, 'error': f'Issue {key} not found'}), 404

    if not current_user.has_project_access(issue.project_id):
        return jsonify({'success': False, 'error': 'Forbidden'}), 403

    payload = request.get_json(silent=True) or request.form
    target_status = payload.get('target_status')
    notes = payload.get('notes', '')

    success, message = WorkflowService.transition_issue(
        issue=issue,
        new_status=target_status,
        user=current_user,
        notes=notes
    )

    if success:
        return jsonify({
            'success': True,
            'message': message,
            'new_status': issue.status,
            'status_display': issue.status_display,
        })
    else:
        return jsonify({'success': False, 'error': message}), 400


@api_bp.route('/issues/<key>/suggestions', methods=['GET'])
@login_required
def get_suggestions(key):
    """Get deterministic classification, debugging steps, and duplicate matches."""
    issue = IssueService.get_issue_by_key(key)
    if not issue:
        return jsonify({'success': False, 'error': f'Issue {key} not found'}), 404

    if not current_user.has_project_access(issue.project_id):
        return jsonify({'success': False, 'error': 'Forbidden'}), 403

    if current_user.is_reporter:
        return jsonify({'success': False, 'error': 'Forbidden'}), 403

    suggestions = ResolutionAssistant.get_suggestions(issue)
    return jsonify({
        'success': True,
        'data': suggestions,
    })


@api_bp.route('/guide/tickets', methods=['GET'])
@login_required
def guide_tickets():
    """Tickets the "Guide me" walkthroughs can be run on."""
    return jsonify({'success': True, **guide_service.ticket_choices(current_user)})


@api_bp.route('/guide/tickets/<key>', methods=['GET'])
@login_required
def guide_ticket_hints(key):
    """History-based hints for one ticket."""
    issue = IssueService.get_issue_by_key(key)
    if not issue:
        return jsonify({'success': False, 'error': f'Issue {key} not found'}), 404

    if not current_user.has_project_access(issue.project_id):
        return jsonify({'success': False, 'error': 'Forbidden'}), 403

    return jsonify({'success': True, **guide_service.ticket_hints(issue, current_user)})


@api_bp.route('/classify', methods=['POST'])
@login_required
def classify_text():
    """Real-time recommendation of category, severity, and priority for issue drafts."""
    payload = request.get_json(silent=True) or request.form
    title = payload.get('title', '')
    description = payload.get('description', '')
    component = payload.get('component', '')
    issue_type = payload.get('issue_type', 'bug')

    result = ClassificationService.classify_issue(
        title=title,
        description=description,
        component=component,
        issue_type=issue_type
    )

    return jsonify({
        'success': True,
        'data': result,
    })


@api_bp.route('/notifications', methods=['GET'])
@login_required
def get_notifications():
    """Fetch unread notifications for current user."""
    unread_only = request.args.get('unread_only', 'false').lower() == 'true'
    notifications = NotificationService.get_user_notifications(
        user_id=current_user.id,
        unread_only=unread_only,
        limit=20
    )
    unread_count = NotificationService.get_unread_count(current_user.id)

    return jsonify({
        'success': True,
        'unread_count': unread_count,
        'data': [n.to_dict() for n in notifications],
    })


@api_bp.route('/notifications/<int:notification_id>/read', methods=['POST'])
@login_required
def mark_notification_read(notification_id):
    """Mark a notification as read."""
    success = NotificationService.mark_as_read(notification_id, current_user.id)
    return jsonify({'success': success})


@api_bp.route('/notifications/read-all', methods=['POST'])
@login_required
def mark_all_notifications_read():
    """Mark all user notifications as read."""
    count = NotificationService.mark_all_read(current_user.id)
    return jsonify({'success': True, 'marked_count': count})


@api_bp.route('/search', methods=['GET'])
@login_required
def search():
    """Instant search across issues by key or title."""
    query = request.args.get('q', '').strip()
    if not query or len(query) < 2:
        return jsonify({'success': True, 'data': []})

    results = IssueService.search_issues(query_string=query, limit=10, user=current_user)
    accessible = [issue.to_dict() for issue in results]

    return jsonify({
        'success': True,
        'data': accessible,
    })


@api_bp.route('/analytics/overview', methods=['GET'])
@login_required
def analytics_overview():
    """Get secure dashboard KPI statistics."""

    scope, error = _get_analytics_scope()

    if error:
        return error

    stats = AnalyticsService.get_overview_stats(**scope)

    return jsonify({
        'success': True,
        'data': stats
    })


@api_bp.route('/analytics/resolution-times', methods=['GET'])
@login_required
def analytics_resolution_times():
    """Get resolution time metrics."""

    scope, error = _get_analytics_scope()

    if error:
        return error

    data = AnalyticsService.get_resolution_times(**scope)

    return jsonify({
        'success': True,
        'data': data
    })


@api_bp.route('/analytics/charts/<chart_type>', methods=['GET'])
@login_required
def get_chart_data(chart_type):
    """Get project-authorized analytics chart data."""

    scope, error = _get_analytics_scope()

    if error:
        return error

    if chart_type == 'status':

        data = AnalyticsService.get_status_distribution(
            **scope
        )

    elif chart_type == 'severity':

        data = AnalyticsService.get_severity_distribution(
            **scope
        )

    elif chart_type == 'category':

        data = AnalyticsService.get_category_distribution(
            **scope
        )

    elif chart_type == 'timeline':

        raw_days = request.args.get('days', '30')

        try:
            days = int(raw_days)

        except (TypeError, ValueError):
            return jsonify({
                'success': False,
                'error': 'days must be an integer'
            }), 400

        if not 1 <= days <= 365:
            return jsonify({
                'success': False,
                'error': 'days must be between 1 and 365'
            }), 400

        data = AnalyticsService.get_issues_over_time(
            days=days,
            **scope
        )

    elif chart_type == 'lifecycle':

        raw_days = request.args.get('days', '30')

        try:
            days = int(raw_days)
        except (TypeError, ValueError):
            return jsonify({
                'success': False,
                'error': 'days must be an integer'
            }), 400

        if not 1 <= days <= 365:
            return jsonify({
                'success': False,
                'error': 'days must be between 1 and 365'
            }), 400

        data = AnalyticsService.get_issue_lifecycle_over_time(
            days=days,
            **scope
        )

    else:

        return jsonify({
            'success': False,
            'error': f'Unknown chart type {chart_type}'
        }), 400

    return jsonify({
        'success': True,
        'data': data
    })


# Register extended REST API v1 write & CRUD endpoints
from routes import api_write as _api_write  # noqa: E402, F401


# Register extended REST API v1 write & CRUD endpoints
from routes import api_write as _api_write  # noqa: E402, F401