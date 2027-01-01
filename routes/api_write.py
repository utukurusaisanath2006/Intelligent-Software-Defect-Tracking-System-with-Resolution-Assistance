"""Extended REST API v1 write & CRUD endpoints (issues, comments, labels, projects, sprints, releases, users)."""

from datetime import datetime, timezone
from flask import jsonify, request
from flask_login import login_required, current_user

from extensions import db
from models.comment import Comment
from models.features import Label, LABEL_COLOR_KEYS
from models.issue import Issue
from models.project import Project, ProjectMembership
from models.release import Release
from models.sprint import Sprint
from models.user import User
from routes.api import api_bp, _get_analytics_scope
from services.analytics_service import AnalyticsService
from services.classification_service import ClassificationService
from services.issue_service import IssueService
from services.notification_service import NotificationService


def _parse_date(raw_val):
    if not raw_val:
        return None
    try:
        return datetime.strptime(str(raw_val).strip(), '%Y-%m-%d').date()
    except ValueError:
        return None


def _json_body():
    data = request.get_json(silent=True)
    return data if isinstance(data, dict) else {}


def _user_dict(u):
    return {
        'id': u.id,
        'email': u.email,
        'username': u.username,
        'full_name': u.full_name,
        'role': u.role,
        'is_active': bool(u.is_active),
    }


# ---------------- Issues Write CRUD & Assignment ----------------

@api_bp.route('/issues', methods=['POST'])
@login_required
def api_create_issue():
    """Create a new issue via REST API."""
    body = _json_body()
    project_id = body.get('project_id')
    title = str(body.get('title', '')).strip()
    if not project_id or not title:
        return jsonify({'success': False, 'error': 'project_id and title are required'}), 400
    try:
        project_id = int(project_id)
    except (TypeError, ValueError):
        return jsonify({'success': False, 'error': 'Invalid project_id'}), 400
    project = db.session.get(Project, project_id)
    if not project:
        return jsonify({'success': False, 'error': 'Project not found'}), 404
    if not current_user.has_project_access(project.id):
        return jsonify({'success': False, 'error': 'Forbidden'}), 403

    description = str(body.get('description', '')).strip()
    issue_type = body.get('issue_type', Issue.TYPE_BUG)
    if issue_type not in Issue.VALID_TYPES:
        issue_type = Issue.TYPE_BUG

    cls = ClassificationService.classify_issue(
        title=title, description=description,
        component=str(body.get('component', '')), issue_type=issue_type,
    )
    severity = cls['suggested_severity'] if current_user.is_reporter else body.get('severity', cls['suggested_severity'])
    priority = cls['suggested_priority'] if current_user.is_reporter else body.get('priority', cls['suggested_priority'])
    if severity not in Issue.VALID_SEVERITIES:
        severity = cls['suggested_severity']
    if priority not in Issue.VALID_PRIORITIES:
        priority = cls['suggested_priority']

    issue = IssueService.create_issue({
        'title': title[:200],
        'description': description,
        'issue_type': issue_type,
        'category': body.get('category', cls['suggested_category']),
        'severity': severity,
        'predicted_severity': cls['suggested_severity'],
        'priority': priority,
        'component': str(body.get('component', '')).strip()[:100],
        'environment': str(body.get('environment', '')).strip()[:200],
        'browser': str(body.get('browser', '')).strip()[:100],
        'os_info': str(body.get('os_info', '')).strip()[:100],
        'app_version': str(body.get('app_version', '')).strip()[:60],
        'due_date': _parse_date(body.get('due_date')),
    }, reporter=current_user, project=project)

    return jsonify({'success': True, 'data': issue.to_dict()}), 201


@api_bp.route('/issues/<key>', methods=['PATCH'])
@login_required
def api_update_issue(key):
    """Update an issue via REST API."""
    issue = IssueService.get_issue_by_key(key)
    if not issue:
        return jsonify({'success': False, 'error': f'Issue {key} not found'}), 404
    if not current_user.has_project_access(issue.project_id):
        return jsonify({'success': False, 'error': 'Forbidden'}), 403
    if not (current_user.is_admin or current_user.id in (issue.assignee_id, issue.reporter_id)):
        return jsonify({'success': False, 'error': 'Forbidden'}), 403

    body = _json_body()
    updates = {}
    for field in ('title', 'description', 'component', 'environment', 'browser', 'os_info', 'app_version',
                  'steps_to_reproduce', 'expected_result', 'actual_result'):
        if field in body:
            updates[field] = str(body[field] or '')
    if not current_user.is_reporter:
        if body.get('severity') in Issue.VALID_SEVERITIES:
            updates['severity'] = body['severity']
        if body.get('priority') in Issue.VALID_PRIORITIES:
            updates['priority'] = body['priority']
        if body.get('category') in Issue.VALID_CATEGORIES:
            updates['category'] = body['category']
        if 'root_cause' in body:
            updates['root_cause'] = str(body['root_cause'] or '')
        if 'resolution_notes' in body:
            updates['resolution_notes'] = str(body['resolution_notes'] or '')
        if 'due_date' in body:
            updates['due_date'] = _parse_date(body['due_date'])

    IssueService.update_issue(issue, updates, user=current_user)
    return jsonify({'success': True, 'data': issue.to_dict()})


@api_bp.route('/issues/<key>', methods=['DELETE'])
@login_required
def api_delete_or_archive_issue(key):
    """Archive an issue (or permanently delete when ?permanent=1 by admin)."""
    issue = IssueService.get_issue_by_key(key)
    if not issue:
        return jsonify({'success': False, 'error': f'Issue {key} not found'}), 404
    if not (current_user.is_admin or current_user.id in (issue.assignee_id, issue.reporter_id)):
        return jsonify({'success': False, 'error': 'Forbidden'}), 403

    if request.args.get('permanent') == '1':
        if not current_user.is_admin:
            return jsonify({'success': False, 'error': 'Admin required for delete'}), 403
        IssueService.archive_issue(issue, current_user)
        issue.status = Issue.STATUS_CLOSED
        db.session.commit()
        return jsonify({'success': True, 'archived': True, 'closed': True, 'issue_key': key})

    IssueService.archive_issue(issue, current_user)
    return jsonify({'success': True, 'archived': True, 'issue_key': key})


@api_bp.route('/issues/<key>/assign', methods=['POST'])
@login_required
def api_assign_issue(key):
    """Assign an issue to an active project member via REST API."""
    issue = IssueService.get_issue_by_key(key)
    if not issue:
        return jsonify({'success': False, 'error': f'Issue {key} not found'}), 404
    if not current_user.has_project_access(issue.project_id):
        return jsonify({'success': False, 'error': 'Forbidden'}), 403
    if not (current_user.is_admin or current_user.is_developer):
        return jsonify({'success': False, 'error': 'Forbidden'}), 403

    body = _json_body()
    assignee_id = body.get('assignee_id')
    if assignee_id is None:
        assignee = None
    else:
        assignee = db.session.get(User, int(assignee_id))
        if not assignee or not assignee.is_active or not assignee.has_project_access(issue.project_id):
            return jsonify({'success': False, 'error': 'Invalid assignee for this project'}), 400
    if current_user.is_developer and not current_user.is_admin and (not assignee or assignee.id != current_user.id):
        return jsonify({'success': False, 'error': 'Developers can only claim issues for themselves'}), 403

    IssueService.assign_issue(issue, assignee, actor=current_user)
    return jsonify({'success': True, 'data': issue.to_dict()})


# ---------------- Comments CRUD ----------------

@api_bp.route('/issues/<key>/comments', methods=['GET', 'POST'])
@login_required
def api_issue_comments(key):
    """List or create (optionally threaded) comments on an issue."""
    issue = IssueService.get_issue_by_key(key)
    if not issue:
        return jsonify({'success': False, 'error': f'Issue {key} not found'}), 404
    if not current_user.has_project_access(issue.project_id):
        return jsonify({'success': False, 'error': 'Forbidden'}), 403

    if request.method == 'GET':
        comments = Comment.query.filter_by(issue_id=issue.id).order_by(Comment.created_at.asc()).all()
        return jsonify({'success': True, 'data': [c.to_dict() for c in comments]})

    body = _json_body()
    text = str(body.get('body', '')).strip()
    if not text:
        return jsonify({'success': False, 'error': 'Comment body is required'}), 400
    parent_id = body.get('parent_id')
    if parent_id:
        parent = Comment.query.filter_by(id=int(parent_id), issue_id=issue.id).first()
        if not parent:
            return jsonify({'success': False, 'error': 'Parent comment not found'}), 404
        parent_id = parent.id

    comment = Comment(issue_id=issue.id, author_id=current_user.id, parent_id=parent_id, body=text)
    db.session.add(comment)
    db.session.commit()
    NotificationService.notify_comment_added(issue, comment, current_user)
    return jsonify({'success': True, 'data': comment.to_dict()}), 201


@api_bp.route('/issues/<key>/comments/<int:comment_id>', methods=['PATCH', 'DELETE'])
@login_required
def api_modify_comment(key, comment_id):
    """Edit or soft-delete a comment (author or admin only)."""
    issue = IssueService.get_issue_by_key(key)
    if not issue:
        return jsonify({'success': False, 'error': f'Issue {key} not found'}), 404
    if not current_user.has_project_access(issue.project_id):
        return jsonify({'success': False, 'error': 'Forbidden'}), 403
    comment = Comment.query.filter_by(id=comment_id, issue_id=issue.id).first()
    if not comment:
        return jsonify({'success': False, 'error': 'Comment not found'}), 404
    if not (current_user.is_admin or comment.author_id == current_user.id):
        return jsonify({'success': False, 'error': 'Forbidden'}), 403

    now = datetime.now(timezone.utc).replace(tzinfo=None)
    if request.method == 'DELETE':
        comment.is_deleted = True
        comment.body = ''
        comment.edited_at = now
        db.session.commit()
        return jsonify({'success': True, 'data': comment.to_dict()})

    body = _json_body()
    new_text = str(body.get('body', '')).strip()
    if not new_text or comment.is_deleted:
        return jsonify({'success': False, 'error': 'Valid non-empty body required'}), 400
    comment.body = new_text
    comment.edited_at = now
    db.session.commit()
    return jsonify({'success': True, 'data': comment.to_dict()})


# ---------------- Attachments Metadata & Upload ----------------

@api_bp.route('/issues/<key>/attachments', methods=['GET', 'POST'])
@login_required
def api_issue_attachments(key):
    """List or upload validated attachments for an issue."""
    from routes.issues import _save_validated_attachment

    issue = IssueService.get_issue_by_key(key)
    if not issue:
        return jsonify({'success': False, 'error': f'Issue {key} not found'}), 404
    if not current_user.has_project_access(issue.project_id):
        return jsonify({'success': False, 'error': 'Forbidden'}), 403

    if request.method == 'GET':
        items = [
            {
                'id': a.id,
                'original_filename': a.original_filename,
                'content_type': a.content_type,
                'file_size': a.file_size,
                'created_at': a.created_at.isoformat() if a.created_at else None,
            }
            for a in issue.attachments.all()
        ]
        return jsonify({'success': True, 'data': items})

    file = request.files.get('file')
    if not file or not file.filename:
        return jsonify({'success': False, 'error': 'No file provided'}), 400
    attachment, err = _save_validated_attachment(issue, file)
    if err:
        return jsonify({'success': False, 'error': err}), 400
    return jsonify({
        'success': True,
        'data': {
            'id': attachment.id,
            'original_filename': attachment.original_filename,
            'file_size': attachment.file_size,
        },
    }), 201


# ---------------- Labels ----------------

@api_bp.route('/labels', methods=['GET', 'POST'])
@login_required
def api_labels():
    """List or create reusable issue labels."""
    if request.method == 'GET':
        labels = Label.query.order_by(Label.name.asc()).all()
        return jsonify({'success': True, 'data': [l.to_dict() for l in labels]})
    if current_user.is_reporter:
        return jsonify({'success': False, 'error': 'Forbidden'}), 403
    body = _json_body()
    name = Label.normalize_name(body.get('name', ''))
    color = body.get('color', 'pine')
    if color not in LABEL_COLOR_KEYS:
        color = 'pine'
    if not name:
        return jsonify({'success': False, 'error': 'Label name is required'}), 400
    project_id = body.get('project_id')
    if project_id:
        project_id = int(project_id)
        if not current_user.has_project_access(project_id):
            return jsonify({'success': False, 'error': 'Forbidden'}), 403
    label = Label.query.filter_by(name=name, project_id=project_id).first()
    if not label:
        label = Label(name=name, color=color, project_id=project_id)
        db.session.add(label)
        db.session.commit()
    return jsonify({'success': True, 'data': label.to_dict()}), 201


@api_bp.route('/issues/<key>/labels', methods=['POST', 'DELETE'])
@login_required
def api_issue_labels(key):
    """Attach or remove a label on an issue."""
    if current_user.is_reporter:
        return jsonify({'success': False, 'error': 'Forbidden'}), 403
    issue = IssueService.get_issue_by_key(key)
    if not issue or not current_user.has_project_access(issue.project_id):
        return jsonify({'success': False, 'error': 'Not found or forbidden'}), 404
    body = _json_body()
    label_id = body.get('label_id')
    label = db.session.get(Label, int(label_id)) if label_id else None
    if not label:
        return jsonify({'success': False, 'error': 'Label not found'}), 404
    if request.method == 'POST' and label not in issue.labels:
        issue.labels.append(label)
        db.session.commit()
    elif request.method == 'DELETE' and label in issue.labels:
        issue.labels.remove(label)
        db.session.commit()
    return jsonify({'success': True, 'data': [l.to_dict() for l in issue.labels]})


# ---------------- Projects ----------------

@api_bp.route('/projects', methods=['GET', 'POST'])
@login_required
def api_projects():
    """List accessible projects or create a new project (admin only)."""
    if request.method == 'GET':
        if current_user.is_admin:
            projects = Project.query.order_by(Project.name.asc()).all()
        else:
            projects = Project.query.join(ProjectMembership).filter(
                ProjectMembership.user_id == current_user.id
            ).order_by(Project.name.asc()).all()
        return jsonify({'success': True, 'data': [
            {'id': p.id, 'key': p.key, 'name': p.name, 'status': p.status, 'description': p.description}
            for p in projects
        ]})
    if not current_user.is_admin:
        return jsonify({'success': False, 'error': 'Admin required'}), 403
    body = _json_body()
    name = str(body.get('name', '')).strip()
    key = str(body.get('key', '')).strip().upper()[:10]
    if not name or not key:
        return jsonify({'success': False, 'error': 'name and key are required'}), 400
    if Project.query.filter_by(key=key).first():
        return jsonify({'success': False, 'error': 'Project key already exists'}), 400
    project = Project(name=name, key=key, description=str(body.get('description', '')).strip(), lead_id=current_user.id)
    db.session.add(project)
    db.session.commit()
    return jsonify({'success': True, 'data': {'id': project.id, 'key': project.key, 'name': project.name, 'status': project.status}}), 201


@api_bp.route('/projects/<int:project_id>', methods=['GET', 'PATCH'])
@login_required
def api_project_detail(project_id):
    """Retrieve or update a project's metadata (PATCH is admin only)."""
    project = db.session.get(Project, project_id)
    if not project:
        return jsonify({'success': False, 'error': 'Project not found'}), 404
    if not current_user.has_project_access(project.id):
        return jsonify({'success': False, 'error': 'Forbidden'}), 403
    if request.method == 'PATCH':
        if not current_user.is_admin:
            return jsonify({'success': False, 'error': 'Admin required'}), 403
        body = _json_body()
        if body.get('name'):
            project.name = str(body['name']).strip()
        if 'description' in body:
            project.description = str(body['description'] or '').strip()
        if body.get('status') in (Project.STATUS_ACTIVE, Project.STATUS_ARCHIVED):
            project.status = body['status']
        db.session.commit()
    return jsonify({'success': True, 'data': {
        'id': project.id, 'key': project.key, 'name': project.name, 'status': project.status, 'description': project.description,
    }})


# ---------------- Sprints ----------------

@api_bp.route('/sprints', methods=['GET', 'POST'])
@login_required
def api_sprints():
    """List accessible sprints or create a new sprint."""
    if request.method == 'GET':
        query = Sprint.query
        if not current_user.is_admin:
            pids = [m.project_id for m in current_user.memberships.all()]
            query = query.filter(Sprint.project_id.in_(pids)) if pids else query.filter(False)
        items = query.order_by(Sprint.created_at.desc()).all()
        return jsonify({'success': True, 'data': [
            {'id': s.id, 'name': s.name, 'project_id': s.project_id, 'status': s.status,
             'start_date': s.start_date.isoformat() if s.start_date else None,
             'end_date': s.end_date.isoformat() if s.end_date else None, 'goal': s.goal}
            for s in items
        ]})
    if not (current_user.is_admin or current_user.is_developer):
        return jsonify({'success': False, 'error': 'Forbidden'}), 403
    body = _json_body()
    project_id = body.get('project_id')
    name = str(body.get('name', '')).strip()
    if not project_id or not name:
        return jsonify({'success': False, 'error': 'project_id and name are required'}), 400
    if not current_user.has_project_access(int(project_id)):
        return jsonify({'success': False, 'error': 'Forbidden'}), 403
    start = _parse_date(body.get('start_date'))
    end = _parse_date(body.get('end_date'))
    if start and end and end < start:
        return jsonify({'success': False, 'error': 'end_date cannot be before start_date'}), 400
    sprint = Sprint(name=name[:120], project_id=int(project_id), goal=str(body.get('goal', '')).strip(), start_date=start, end_date=end)
    db.session.add(sprint)
    db.session.commit()
    return jsonify({'success': True, 'data': {'id': sprint.id, 'name': sprint.name, 'status': sprint.status}}), 201


@api_bp.route('/sprints/<int:sprint_id>', methods=['PATCH', 'DELETE'])
@login_required
def api_sprint_detail(sprint_id):
    """Update a sprint or delete it (admin only; issues return to backlog)."""
    sprint = db.session.get(Sprint, sprint_id)
    if not sprint:
        return jsonify({'success': False, 'error': 'Sprint not found'}), 404
    if not (current_user.is_admin or (current_user.is_developer and current_user.has_project_access(sprint.project_id))):
        return jsonify({'success': False, 'error': 'Forbidden'}), 403
    if request.method == 'DELETE':
        if not current_user.is_admin:
            return jsonify({'success': False, 'error': 'Admin required'}), 403
        Issue.query.filter_by(sprint_id=sprint.id).update({'sprint_id': None})
        db.session.delete(sprint)
        db.session.commit()
        return jsonify({'success': True, 'deleted': True})
    body = _json_body()
    if body.get('name'):
        sprint.name = str(body['name']).strip()[:120]
    if 'goal' in body:
        sprint.goal = str(body['goal'] or '').strip()
    if body.get('status') in Sprint.VALID_STATUSES:
        sprint.status = body['status']
    if 'start_date' in body:
        sprint.start_date = _parse_date(body['start_date'])
    if 'end_date' in body:
        sprint.end_date = _parse_date(body['end_date'])
    if sprint.start_date and sprint.end_date and sprint.end_date < sprint.start_date:
        return jsonify({'success': False, 'error': 'end_date cannot be before start_date'}), 400
    db.session.commit()
    return jsonify({'success': True, 'data': {'id': sprint.id, 'name': sprint.name, 'status': sprint.status}})


# ---------------- Releases ----------------

@api_bp.route('/releases', methods=['GET', 'POST'])
@login_required
def api_releases():
    """List accessible releases or create a new release."""
    if request.method == 'GET':
        query = Release.query
        if not current_user.is_admin:
            pids = [m.project_id for m in current_user.memberships.all()]
            query = query.filter(Release.project_id.in_(pids)) if pids else query.filter(False)
        items = query.order_by(Release.created_at.desc()).all()
        return jsonify({'success': True, 'data': [
            {'id': r.id, 'name': r.name, 'version': r.version, 'project_id': r.project_id, 'status': r.status,
             'release_date': r.release_date.isoformat() if r.release_date else None}
            for r in items
        ]})
    if not (current_user.is_admin or current_user.is_developer):
        return jsonify({'success': False, 'error': 'Forbidden'}), 403
    body = _json_body()
    project_id = body.get('project_id')
    name = str(body.get('name', '')).strip()
    if not project_id or not name:
        return jsonify({'success': False, 'error': 'project_id and name are required'}), 400
    if not current_user.has_project_access(int(project_id)):
        return jsonify({'success': False, 'error': 'Forbidden'}), 403
    release = Release(
        name=name,
        version=str(body.get('version', '')).strip(),
        project_id=int(project_id),
        description=str(body.get('description', '')).strip(),
        status=body.get('status', Release.STATUS_PLANNING) if body.get('status') in Release.VALID_STATUSES else Release.STATUS_PLANNING,
        release_date=_parse_date(body.get('release_date')),
    )
    db.session.add(release)
    db.session.commit()
    return jsonify({'success': True, 'data': {'id': release.id, 'name': release.name, 'version': release.version, 'status': release.status}}), 201


@api_bp.route('/releases/<int:release_id>', methods=['PATCH', 'DELETE'])
@login_required
def api_release_detail(release_id):
    """Update a release or delete it safely (issues are preserved)."""
    release = db.session.get(Release, release_id)
    if not release:
        return jsonify({'success': False, 'error': 'Release not found'}), 404
    if not (current_user.is_admin or (current_user.is_developer and current_user.has_project_access(release.project_id))):
        return jsonify({'success': False, 'error': 'Forbidden'}), 403
    if request.method == 'DELETE':
        Issue.query.filter_by(release_id=release.id).update({'release_id': None})
        db.session.delete(release)
        db.session.commit()
        return jsonify({'success': True, 'deleted': True})
    body = _json_body()
    if body.get('name'):
        release.name = str(body['name']).strip()
    if 'version' in body:
        release.version = str(body['version'] or '').strip()
    if body.get('status') in Release.VALID_STATUSES:
        release.status = body['status']
    if 'release_date' in body:
        release.release_date = _parse_date(body['release_date'])
    db.session.commit()
    return jsonify({'success': True, 'data': {'id': release.id, 'name': release.name, 'status': release.status}})


# ---------------- Users (Admin Only) ----------------

@api_bp.route('/users', methods=['GET', 'POST'])
@login_required
def api_users():
    """List active users or create a new user account (admin only)."""
    if not current_user.is_admin:
        return jsonify({'success': False, 'error': 'Admin required'}), 403
    if request.method == 'GET':
        users = User.query.filter(User.not_deleted()).order_by(User.created_at.desc()).all()
        return jsonify({'success': True, 'data': [_user_dict(u) for u in users]})
    body = _json_body()
    email = str(body.get('email', '')).strip().lower()
    username = str(body.get('username', '')).strip()
    password = str(body.get('password', ''))
    role = body.get('role', User.ROLE_REPORTER)
    if not email or not username or len(password) < 8 or role not in User.VALID_ROLES:
        return jsonify({'success': False, 'error': 'Valid email, username, role, and password (>=8 chars) required'}), 400
    if User.query.filter(db.or_(User.email == email, User.username == username)).first():
        return jsonify({'success': False, 'error': 'Email or username already exists'}), 400
    user = User(
        email=email, username=username, password=password, role=role,
        first_name=str(body.get('first_name', '')).strip(),
        last_name=str(body.get('last_name', '')).strip(),
        email_verified=True,
    )
    db.session.add(user)
    db.session.commit()
    return jsonify({'success': True, 'data': _user_dict(user)}), 201


@api_bp.route('/users/<int:user_id>', methods=['PATCH'])
@login_required
def api_update_user(user_id):
    """Update a user's role, status, or name (admin only)."""
    if not current_user.is_admin:
        return jsonify({'success': False, 'error': 'Admin required'}), 403
    user = db.session.get(User, user_id)
    if not user:
        return jsonify({'success': False, 'error': 'User not found'}), 404
    body = _json_body()
    if body.get('role') in User.VALID_ROLES:
        user.role = body['role']
    if 'is_active' in body:
        user.is_active = bool(body['is_active'])
    if 'first_name' in body:
        user.first_name = str(body['first_name'] or '').strip()
    if 'last_name' in body:
        user.last_name = str(body['last_name'] or '').strip()
    db.session.commit()
    return jsonify({'success': True, 'data': _user_dict(user)})


# ---------------- Extended Quality Analytics ----------------

@api_bp.route('/analytics/quality', methods=['GET'])
@login_required
def api_analytics_quality():
    """Return Time to First Response and Defect Density metrics."""
    scope, error = _get_analytics_scope()
    if error:
        return error
    return jsonify({
        'success': True,
        'data': {
            'time_to_first_response': AnalyticsService.get_time_to_first_response(**scope),
            'defect_density': AnalyticsService.get_defect_density(**scope),
        },
    })


@api_bp.route('/monitoring/metrics', methods=['GET'])
@login_required
def api_monitoring_metrics():
    """Return in-process APM latency, error rate, and DB ping metrics (admin only)."""
    if not current_user.is_admin:
        return jsonify({'success': False, 'error': 'Admin required'}), 403
    from services import monitoring_service
    return jsonify({'success': True, 'data': monitoring_service.get_snapshot()})
