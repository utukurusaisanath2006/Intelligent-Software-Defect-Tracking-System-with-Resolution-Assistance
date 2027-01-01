"""Administration module: users, projects, audit logs, analytics, and system settings."""

import csv
import io
import json
from datetime import datetime, timezone
from flask import Blueprint, render_template, redirect, url_for, flash, request, abort, Response, current_app
from flask_login import login_required, current_user
from extensions import db
from models.user import User
from models.project import Project, ProjectMembership
from models.issue import Issue
from models.activity import Activity
from services.analytics_service import AnalyticsService
from services.security_service import validate_password_strength
from services.user_service import delete_member_account

admin_bp = Blueprint('admin', __name__)


@admin_bp.before_request
@login_required
def require_admin():
    """Enforce administrator role across all admin endpoints."""
    if not current_user.is_admin:
        abort(403)


@admin_bp.route('/overview')
def overview():
    """Admin executive dashboard with quality metrics and activity."""
    stats = AnalyticsService.get_overview_stats()
    recent_activities = Activity.query.order_by(Activity.created_at.desc()).limit(15).all()
    recent_issues = Issue.query.order_by(Issue.created_at.desc()).limit(8).all()
    projects = Project.query.filter_by(status=Project.STATUS_ACTIVE).all()

    return render_template(
        'admin/overview.html',
        stats=stats,
        recent_activities=recent_activities,
        recent_issues=recent_issues,
        projects=projects,
    )


# ---------------- User Management ----------------

@admin_bp.route('/users')
def users():
    """List and filter users."""
    role_filter = request.args.get('role')
    active_filter = request.args.get('active')
    search = request.args.get('q', '').strip()

    query = User.query.filter(User.not_deleted())
    if role_filter:
        query = query.filter_by(role=role_filter)
    if active_filter is not None and active_filter != '':
        query = query.filter_by(is_active=(active_filter == '1'))
    if search:
        s = f"%{search}%"
        query = query.filter(
            (User.username.ilike(s)) |
            (User.email.ilike(s)) |
            (User.first_name.ilike(s)) |
            (User.last_name.ilike(s))
        )

    users_list = query.order_by(User.created_at.desc()).all()
    return render_template(
        'admin/users.html',
        users=users_list,
        role_filter=role_filter,
        active_filter=active_filter,
        search=search,
        valid_roles=User.VALID_ROLES,
    )


@admin_bp.route('/users/new', methods=['GET', 'POST'])
def create_user():
    """Create a new user account."""
    projects = Project.query.filter_by(status=Project.STATUS_ACTIVE).order_by(Project.name.asc()).all()

    if request.method == 'POST':
        username = request.form.get('username', '').strip()
        email = request.form.get('email', '').strip().lower()
        first_name = request.form.get('first_name', '').strip()
        last_name = request.form.get('last_name', '').strip()
        password = request.form.get('password', '')
        role = request.form.get('role', User.ROLE_REPORTER)

        if not username or not email or not password:
            flash('Username, email, and password are required.', 'error')
            return render_template('admin/user_form.html', is_edit=False, valid_roles=User.VALID_ROLES, projects=projects, user_project_ids={p.id for p in projects})

        is_strong, strength_err = validate_password_strength(password)
        if not is_strong:
            flash(strength_err, 'error')
            return render_template('admin/user_form.html', is_edit=False, valid_roles=User.VALID_ROLES, projects=projects, user_project_ids={p.id for p in projects})

        if User.query.filter_by(email=email).first():
            flash('Email is already registered.', 'error')
            return render_template('admin/user_form.html', is_edit=False, valid_roles=User.VALID_ROLES, projects=projects, user_project_ids={p.id for p in projects})

        if User.query.filter_by(username=username).first():
            flash('Username is already taken.', 'error')
            return render_template('admin/user_form.html', is_edit=False, valid_roles=User.VALID_ROLES, projects=projects, user_project_ids={p.id for p in projects})

        user = User(
            username=username,
            email=email,
            first_name=first_name,
            last_name=last_name,
            role=role if role in User.VALID_ROLES else User.ROLE_REPORTER,
            is_active=True,
        )
        user.set_password(password)
        db.session.add(user)
        db.session.flush()

        # Assign project memberships if selected
        selected_project_ids = request.form.getlist('project_ids', type=int)
        for pid in selected_project_ids:
            if db.session.get(Project, pid):
                db.session.add(ProjectMembership(user_id=user.id, project_id=pid, role='member'))

        # Audit activity
        act = Activity(
            actor_id=current_user.id,
            event_type=Activity.EVT_USER_CREATED,
            details=f"User {user.username} ({user.email}) created with role {user.role}",
        )
        db.session.add(act)
        db.session.commit()

        flash(f'User {user.full_name} created successfully.', 'success')
        return redirect(url_for('admin.users'))

    return render_template(
        'admin/user_form.html',
        is_edit=False,
        valid_roles=User.VALID_ROLES,
        projects=projects,
        user_project_ids={p.id for p in projects},
    )


@admin_bp.route('/users/<int:user_id>/edit', methods=['GET', 'POST'])
def edit_user(user_id):
    """Edit user details and role."""
    user = User.query.get_or_404(user_id)
    if user.is_deleted:
        abort(404)
    projects = Project.query.filter_by(status=Project.STATUS_ACTIVE).order_by(Project.name.asc()).all()
    user_project_ids = {m.project_id for m in user.memberships.all()}

    if request.method == 'POST':
        user.first_name = request.form.get('first_name', '').strip()
        user.last_name = request.form.get('last_name', '').strip()
        new_role = request.form.get('role')
        password = request.form.get('password')

        # Safety check: Prevent removing admin role from last active admin
        if user.is_admin and new_role and new_role != User.ROLE_ADMIN:
            admin_count = User.query.filter(User.role == User.ROLE_ADMIN, User.is_active.is_(True), User.not_deleted()).count()
            if admin_count <= 1:
                flash('Cannot revoke admin role from the sole active administrator.', 'error')
                return render_template('admin/user_form.html', is_edit=True, user=user, valid_roles=User.VALID_ROLES, projects=projects, user_project_ids=user_project_ids)

        # Prevent users from modifying their own role
        if user.id == current_user.id and new_role and new_role != user.role:
            flash('You cannot modify your own role.', 'error')
            return render_template('admin/user_form.html', is_edit=True, user=user, valid_roles=User.VALID_ROLES, projects=projects, user_project_ids=user_project_ids)

        if new_role in User.VALID_ROLES:
            user.role = new_role

        if password:
            is_strong, strength_err = validate_password_strength(password)
            if not is_strong:
                flash(strength_err, 'error')
                return render_template('admin/user_form.html', is_edit=True, user=user, valid_roles=User.VALID_ROLES, projects=projects, user_project_ids=user_project_ids)
            user.set_password(password)
            user.invalidate_sessions()

        # Sync project memberships when submitted from UI form
        if request.form.get('manage_projects') == '1':
            selected_ids = set(request.form.getlist('project_ids', type=int))
            existing_memberships = {m.project_id: m for m in user.memberships.all()}
            for pid, membership in existing_memberships.items():
                if pid not in selected_ids:
                    db.session.delete(membership)
            for pid in selected_ids:
                if pid not in existing_memberships and db.session.get(Project, pid):
                    db.session.add(ProjectMembership(user_id=user.id, project_id=pid, role='member'))

        act = Activity(
            actor_id=current_user.id,
            event_type=Activity.EVT_USER_UPDATED,
            details=f"User {user.username} profile updated",
        )
        db.session.add(act)
        db.session.commit()

        flash(f'User {user.full_name} updated successfully.', 'success')
        return redirect(url_for('admin.users'))

    return render_template(
        'admin/user_form.html',
        is_edit=True,
        user=user,
        valid_roles=User.VALID_ROLES,
        projects=projects,
        user_project_ids=user_project_ids,
    )


@admin_bp.route('/users/<int:user_id>/toggle-active', methods=['POST'])
def toggle_user_active(user_id):
    """Activate or deactivate user account."""
    user = User.query.get_or_404(user_id)
    if user.is_deleted:
        abort(404)

    # Safety: Cannot deactivate self or the last active admin
    if user.id == current_user.id:
        flash('You cannot deactivate your own account.', 'error')
        return redirect(url_for('admin.users'))

    if user.is_admin and user.is_active:
        admin_count = User.query.filter(User.role == User.ROLE_ADMIN, User.is_active.is_(True), User.not_deleted()).count()
        if admin_count <= 1:
            flash('Cannot deactivate the sole remaining active administrator.', 'error')
            return redirect(url_for('admin.users'))

    user.is_active = not user.is_active
    status_str = "activated" if user.is_active else "deactivated"

    act = Activity(
        actor_id=current_user.id,
        event_type=Activity.EVT_USER_UPDATED,
        details=f"User {user.username} was {status_str}",
    )
    db.session.add(act)
    db.session.commit()

    flash(f'User {user.full_name} has been {status_str}.', 'success')
    return redirect(url_for('admin.users'))


@admin_bp.route('/users/<int:user_id>/delete', methods=['POST'])
def delete_user(user_id):
    """Delete a non-admin member account, keeping its history."""
    user = db.session.get(User, user_id)
    if not user or user.is_deleted:
        abort(404)

    if user.is_admin:
        flash('Administrator accounts cannot be deleted.', 'error')
        return redirect(url_for('admin.users'))

    full_name = user.full_name
    try:
        delete_member_account(user, actor_user=current_user)
    except ValueError as exc:
        flash(str(exc), 'error')
        return redirect(url_for('admin.users'))

    flash(f'Member {full_name} has been deleted.', 'success')
    return redirect(url_for('admin.users'))


# ---------------- Project Management ----------------

@admin_bp.route('/projects')
def projects():
    """List all projects for administration."""
    all_projects = Project.query.order_by(Project.created_at.desc()).all()
    return render_template('admin/projects.html', projects=all_projects)


@admin_bp.route('/projects/new', methods=['GET', 'POST'])
def create_project():
    """Create a new project."""
    if request.method == 'POST':
        name = request.form.get('name', '').strip()
        key = request.form.get('key', '').strip().upper()
        description = request.form.get('description', '').strip()

        if not name or not key:
            flash('Project name and key are required.', 'error')
            return render_template('admin/project_form.html', is_edit=False)

        if Project.query.filter_by(key=key).first():
            flash(f'Project key "{key}" is already in use.', 'error')
            return render_template('admin/project_form.html', is_edit=False)

        project = Project(name=name, key=key, description=description, status=Project.STATUS_ACTIVE)
        db.session.add(project)
        db.session.flush()

        # Add creator as manager
        membership = ProjectMembership(user_id=current_user.id, project_id=project.id, role='manager')
        db.session.add(membership)

        act = Activity(
            actor_id=current_user.id,
            project_id=project.id,
            event_type=Activity.EVT_PROJECT_CREATED,
            details=f"Project {project.key} ({project.name}) created",
        )
        db.session.add(act)
        db.session.commit()

        flash(f'Project "{name}" ({key}) created successfully.', 'success')
        return redirect(url_for('admin.projects'))

    return render_template('admin/project_form.html', is_edit=False)


@admin_bp.route('/projects/<int:project_id>/edit', methods=['GET', 'POST'])
def edit_project(project_id):
    """Edit project properties."""
    project = Project.query.get_or_404(project_id)

    if request.method == 'POST':
        project.name = request.form.get('name', project.name).strip()
        project.description = request.form.get('description', project.description).strip()
        new_status = request.form.get('status', project.status)
        if new_status in [Project.STATUS_ACTIVE, Project.STATUS_ARCHIVED]:
            project.status = new_status

        act = Activity(
            actor_id=current_user.id,
            project_id=project.id,
            event_type=Activity.EVT_PROJECT_UPDATED,
            details=f"Project {project.key} configuration updated",
        )
        db.session.add(act)
        db.session.commit()

        flash(f'Project {project.name} updated successfully.', 'success')
        return redirect(url_for('admin.projects'))

    return render_template('admin/project_form.html', is_edit=True, project=project)


@admin_bp.route('/projects/<int:project_id>/archive', methods=['POST'])
def archive_project(project_id):
    """Archive project while preserving issue and audit history."""
    project = Project.query.get_or_404(project_id)
    project.status = Project.STATUS_ARCHIVED

    act = Activity(
        actor_id=current_user.id,
        project_id=project.id,
        event_type=Activity.EVT_PROJECT_UPDATED,
        details=f"Project {project.key} was archived",
    )
    db.session.add(act)
    db.session.commit()

    flash(f'Project {project.name} has been archived.', 'info')
    return redirect(url_for('admin.projects'))


@admin_bp.route('/projects/<int:project_id>/members', methods=['POST'])
def manage_project_members(project_id):
    """Add or remove members from a project."""
    project = Project.query.get_or_404(project_id)
    action = request.form.get('action')
    user_id = request.form.get('user_id', type=int)

    if action == 'add' and user_id:
        if not ProjectMembership.query.filter_by(project_id=project.id, user_id=user_id).first():
            m = ProjectMembership(project_id=project.id, user_id=user_id, role='member')
            db.session.add(m)
            db.session.commit()
            flash('Member added to project.', 'success')
    elif action == 'remove' and user_id:
        m = ProjectMembership.query.filter_by(project_id=project.id, user_id=user_id).first()
        if m:
            db.session.delete(m)
            db.session.commit()
            flash('Member removed from project.', 'info')

    return redirect(url_for('projects.view_project', project_id=project_id))


# ---------------- Analytics & CSV Export ----------------

@admin_bp.route('/analytics')
def analytics():
    """Quality metrics, defect density, resolution times, and team workload."""
    project_id = request.args.get('project_id', type=int)
    projects = Project.query.filter_by(status=Project.STATUS_ACTIVE).all()

    stats = AnalyticsService.get_overview_stats(project_id=project_id)
    resolution_times = AnalyticsService.get_resolution_times(project_id=project_id)
    backlog_health = AnalyticsService.get_backlog_health(project_id=project_id)
    developer_workload = AnalyticsService.get_developer_workload(project_id=project_id)
    project_comparison = AnalyticsService.get_project_comparison()
    ml_feedback = AnalyticsService.get_ml_feedback_stats(project_id=project_id)
    ttfr = AnalyticsService.get_time_to_first_response(project_id=project_id)
    density = AnalyticsService.get_defect_density(project_id=project_id)

    return render_template(
        'admin/analytics.html',
        projects=projects,
        selected_project_id=project_id,
        stats=stats,
        resolution_times=resolution_times,
        backlog_health=backlog_health,
        developer_workload=developer_workload,
        project_comparison=project_comparison,
        ml_feedback=ml_feedback,
        ttfr=ttfr,
        density=density,
    )


@admin_bp.route('/analytics/export/pdf')
def export_pdf():
    """Export quality analytics report as a downloadable PDF."""
    from services.pdf_service import build_analytics_pdf

    project_id = request.args.get('project_id', type=int)
    project = db.session.get(Project, project_id) if project_id else None
    scope_label = project.name if project else 'All Active Projects'

    stats = AnalyticsService.get_overview_stats(project_id=project_id)
    resolution_times = AnalyticsService.get_resolution_times(project_id=project_id)
    developer_workload = AnalyticsService.get_developer_workload(project_id=project_id)
    project_comparison = AnalyticsService.get_project_comparison()
    ttfr = AnalyticsService.get_time_to_first_response(project_id=project_id)
    density = AnalyticsService.get_defect_density(project_id=project_id)

    pdf_bytes = build_analytics_pdf(
        stats=stats,
        resolution_times=resolution_times,
        workload=developer_workload,
        project_comparison=project_comparison,
        ttfr=ttfr,
        density=density,
        scope_label=scope_label,
    )
    filename = f"intellitrack_report_{datetime.now(timezone.utc).strftime('%Y%m%d_%H%M%S')}.pdf"
    return Response(
        pdf_bytes,
        mimetype='application/pdf',
        headers={'Content-Disposition': f'attachment; filename="{filename}"'},
    )


def _csv_safe_cell(value):
    """Prefix spreadsheet formula characters to prevent CSV formula injection."""
    if value is None:
        return ''
    text = str(value)
    if text and text[0] in ('=', '+', '-', '@', '\t', '\r'):
        return "'" + text
    return text


MAX_CSV_IMPORT_ROWS = 200


@admin_bp.route('/analytics/export')
def export_csv():
    """Export filtered issue data as CSV."""
    project_id = request.args.get('project_id', type=int)
    query = Issue.query
    if project_id:
        query = query.filter_by(project_id=project_id)

    issues = query.order_by(Issue.created_at.desc()).all()

    output = io.StringIO()
    writer = csv.writer(output)
    writer.writerow([
        'Issue Key', 'Title', 'Type', 'Category', 'Severity', 'Priority',
        'Status', 'Project', 'Component', 'Reporter', 'Assignee',
        'Created At', 'Resolved At'
    ])

    for issue in issues:
        writer.writerow([
            _csv_safe_cell(issue.issue_key),
            _csv_safe_cell(issue.title),
            _csv_safe_cell(issue.issue_type),
            _csv_safe_cell(issue.category),
            _csv_safe_cell(issue.severity),
            _csv_safe_cell(issue.priority),
            _csv_safe_cell(issue.status),
            _csv_safe_cell(issue.project.name if issue.project else ''),
            _csv_safe_cell(issue.component),
            _csv_safe_cell(issue.reporter.full_name if issue.reporter else ''),
            _csv_safe_cell(issue.assignee.full_name if issue.assignee else 'Unassigned'),
            issue.created_at.strftime('%Y-%m-%d %H:%M:%S') if issue.created_at else '',
            issue.resolved_at.strftime('%Y-%m-%d %H:%M:%S') if issue.resolved_at else '',
        ])

    output.seek(0)
    filename = f"intellitrack_issues_{datetime.now(timezone.utc).replace(tzinfo=None).strftime('%Y%m%d_%H%M%S')}.csv"
    return Response(
        output.getvalue(),
        mimetype="text/csv",
        headers={"Content-Disposition": f"attachment; filename={filename}"}
    )


@admin_bp.route('/issues/import', methods=['POST'])
def import_csv():
    """Bulk import issues from a CSV file with automatic classification and assignment."""
    project_id = request.form.get('project_id', type=int)
    file = request.files.get('csv_file')

    project = db.session.get(Project, project_id) if project_id else None
    if not project:
        flash('Please select a valid target project for CSV import.', 'error')
        return redirect(url_for('issues.list_issues'))

    if not file or not file.filename or not file.filename.lower().endswith('.csv'):
        flash('Please upload a valid .csv file.', 'error')
        return redirect(url_for('issues.list_issues'))

    try:
        content = file.read().decode('utf-8-sig')
    except UnicodeDecodeError:
        flash('CSV file must be UTF-8 encoded.', 'error')
        return redirect(url_for('issues.list_issues'))

    from services.classification_service import ClassificationService
    from services.issue_service import IssueService
    from services.assignment_service import AssignmentService

    reader = csv.DictReader(io.StringIO(content))
    rows = list(reader)
    if len(rows) > MAX_CSV_IMPORT_ROWS:
        flash(f'CSV import is limited to {MAX_CSV_IMPORT_ROWS} rows per upload (received {len(rows)}).', 'error')
        return redirect(url_for('issues.list_issues'))
    imported = 0
    for row in rows:
        norm = {str(k).strip().lower(): (v or '').strip() for k, v in row.items() if k}
        title = norm.get('title', '')
        if not title:
            continue
        description = norm.get('description', '')
        issue_type = norm.get('issue_type', norm.get('type', Issue.TYPE_BUG)).lower()
        if issue_type not in Issue.VALID_TYPES:
            issue_type = Issue.TYPE_BUG
        classification = ClassificationService.classify_issue(
            title=title,
            description=description,
            component=norm.get('component', ''),
            issue_type=issue_type,
        )
        category = norm.get('category', '').lower()
        if category not in Issue.VALID_CATEGORIES:
            category = classification['suggested_category']
        severity = norm.get('severity', '').lower()
        if severity not in Issue.VALID_SEVERITIES:
            severity = classification['suggested_severity']
        priority = norm.get('priority', '').lower()
        if priority not in Issue.VALID_PRIORITIES:
            priority = classification['suggested_priority']

        issue = IssueService.create_issue({
            'title': title[:200],
            'description': description,
            'issue_type': issue_type,
            'category': category,
            'severity': severity,
            'predicted_severity': classification['suggested_severity'],
            'priority': priority,
            'component': norm.get('component', '')[:100],
            'environment': norm.get('environment', '')[:200],
        }, reporter=current_user, project=project)

        if current_app.config.get('AUTO_ASSIGN', True):
            AssignmentService.auto_assign(issue, actor=current_user)
        imported += 1

    if imported == 0:
        flash('No valid issue rows (requiring a "title" column) were found in the CSV.', 'error')
    else:
        flash(f'Successfully imported {imported} issue(s) into {project.name}.', 'success')
    return redirect(url_for('issues.list_issues', project_id=project.id))


# ---------------- Audit Log ----------------

@admin_bp.route('/activity')
def activity_log():
    """Audit history of all workflow events, modifications, and administrative operations."""
    page = request.args.get('page', 1, type=int)
    per_page = 30
    event_type = request.args.get('event_type')
    actor_id = request.args.get('actor_id', type=int)

    query = Activity.query
    if event_type:
        query = query.filter_by(event_type=event_type)
    if actor_id:
        query = query.filter_by(actor_id=actor_id)

    pagination = query.order_by(Activity.created_at.desc()).paginate(page=page, per_page=per_page, error_out=False)
    users = User.query.filter_by(is_active=True).all()

    return render_template(
        'admin/activity.html',
        pagination=pagination,
        activities=pagination.items,
        users=users,
        selected_event=event_type,
        selected_actor_id=actor_id,
    )


@admin_bp.route('/activity/export')
def export_activity_jsonl():
    """Export immutable audit trail as NDJSON/JSONL for SIEM or central log ingestion."""
    activities = Activity.query.order_by(Activity.created_at.asc()).all()
    lines = [json.dumps(act.to_dict(), default=str) for act in activities]
    payload = '\n'.join(lines) + ('\n' if lines else '')
    filename = f"intellitrack_audit_{datetime.now(timezone.utc).replace(tzinfo=None).strftime('%Y%m%d_%H%M%S')}.jsonl"
    resp = Response(
        payload,
        mimetype='application/x-ndjson',
        headers={'Content-Disposition': f'attachment; filename={filename}'},
    )
    resp.headers['X-Content-Type-Options'] = 'nosniff'
    return resp


# ---------------- Settings ----------------

@admin_bp.route('/settings')
def settings():
    """System configuration parameters and workflow rules."""
    return render_template(
        'admin/settings.html',
        app_config=current_app.config,
    )


# ---------------- Custom Role Permission Matrix ----------------

@admin_bp.route('/permissions', methods=['GET', 'POST'])
def permissions_matrix():
    """View and edit custom role permissions for non-admin roles."""
    from models.enterprise import PERMISSION_KEYS, RolePermission
    from services import config_service

    roles, lookup = config_service.get_permission_matrix()
    if request.method == 'POST':
        for role in roles:
            for perm_key, _label in PERMISSION_KEYS:
                field = f'perm__{role}__{perm_key}'
                allowed = request.form.get(field) == '1'
                row = RolePermission.query.filter_by(role=role, permission=perm_key).first()
                if row:
                    row.allowed = allowed
                else:
                    db.session.add(RolePermission(role=role, permission=perm_key, allowed=allowed))
        db.session.add(Activity(
            actor_id=current_user.id,
            event_type=Activity.EVT_SECURITY_EVENT,
            field_name='role_permissions',
            details='Updated custom role permission matrix.',
        ))
        db.session.commit()
        flash('Role permission matrix saved.', 'success')
        return redirect(url_for('admin.permissions_matrix'))

    return render_template(
        'admin/permissions.html',
        roles=roles,
        permission_keys=PERMISSION_KEYS,
        lookup=lookup,
    )


# ---------------- Admin Config Editor (Categories/Severities/Priorities/Statuses) ----------------

@admin_bp.route('/config')
def config_editor():
    """Manage display labels, colors, ordering, and active state for system options."""
    from models.enterprise import SystemConfigOption
    from models.features import LABEL_COLOR_KEYS
    from services import config_service

    grouped = config_service.get_options_by_group()
    return render_template(
        'admin/config.html',
        grouped=grouped,
        groups=SystemConfigOption.VALID_GROUPS,
        colors=LABEL_COLOR_KEYS,
    )


@admin_bp.route('/config/add', methods=['POST'])
def config_add():
    """Add a new configurable option."""
    import re
    from models.enterprise import SystemConfigOption
    from models.features import LABEL_COLOR_KEYS

    group = request.form.get('option_group', '').strip()
    label = request.form.get('label', '').strip()[:80]
    raw_key = request.form.get('key', '').strip().lower() or re.sub(r'[^a-z0-9_]+', '_', label.lower()).strip('_')
    color = request.form.get('color', 'pine').strip()
    if color not in LABEL_COLOR_KEYS:
        color = 'pine'
    if group not in SystemConfigOption.VALID_GROUPS or not raw_key or not label:
        flash('Group, key, and label are required.', 'error')
        return redirect(url_for('admin.config_editor'))
    if SystemConfigOption.query.filter_by(option_group=group, key=raw_key).first():
        flash(f'Option "{raw_key}" already exists in {group}.', 'error')
        return redirect(url_for('admin.config_editor'))
    db.session.add(SystemConfigOption(
        option_group=group,
        key=raw_key[:40],
        label=label,
        color=color,
        sort_order=request.form.get('sort_order', 50, type=int) or 50,
        is_active=True,
    ))
    db.session.commit()
    flash(f'Added "{label}" to {group}.', 'success')
    return redirect(url_for('admin.config_editor'))


@admin_bp.route('/config/<int:opt_id>/toggle', methods=['POST'])
def config_toggle(opt_id):
    from models.enterprise import SystemConfigOption
    opt = SystemConfigOption.query.get_or_404(opt_id)
    opt.is_active = not opt.is_active
    db.session.commit()
    flash(f'{opt.label} {"enabled" if opt.is_active else "disabled"}.', 'success')
    return redirect(url_for('admin.config_editor'))


@admin_bp.route('/config/<int:opt_id>/update', methods=['POST'])
def config_update(opt_id):
    from models.enterprise import SystemConfigOption
    from models.features import LABEL_COLOR_KEYS
    opt = SystemConfigOption.query.get_or_404(opt_id)
    label = request.form.get('label', '').strip()[:80]
    color = request.form.get('color', opt.color).strip()
    if label:
        opt.label = label
    if color in LABEL_COLOR_KEYS:
        opt.color = color
    opt.sort_order = request.form.get('sort_order', opt.sort_order, type=int)
    db.session.commit()
    flash(f'Updated "{opt.label}".', 'success')
    return redirect(url_for('admin.config_editor'))


# ---------------- Backup, Recovery & Data Archival ----------------

@admin_bp.route('/data')
def data_management():
    """Database backup export, safe metadata restore, and bulk archival console."""
    from services import backup_service
    counts = backup_service.get_table_counts()
    return render_template('admin/data.html', counts=counts)


@admin_bp.route('/data/backup.json')
def download_backup():
    """Download portable JSON snapshot (excludes password hashes & secrets)."""
    from services import backup_service
    snapshot = backup_service.export_json_backup()
    payload = json.dumps(snapshot, indent=2, default=str)
    filename = f"intellitrack_backup_{datetime.now(timezone.utc).strftime('%Y%m%d_%H%M%S')}.json"
    resp = Response(
        payload,
        mimetype='application/json',
        headers={'Content-Disposition': f'attachment; filename="{filename}"'},
    )
    resp.headers['X-Content-Type-Options'] = 'nosniff'
    return resp


@admin_bp.route('/data/restore', methods=['POST'])
def restore_backup():
    """Restore metadata (labels, config options, permissions) from backup JSON."""
    from services import backup_service
    file = request.files.get('backup_file')
    if not file or not file.filename:
        flash('Please upload a valid JSON backup file.', 'error')
        return redirect(url_for('admin.data_management'))
    try:
        payload = json.loads(file.read().decode('utf-8'))
    except (ValueError, UnicodeDecodeError):
        flash('Uploaded file is not valid UTF-8 JSON.', 'error')
        return redirect(url_for('admin.data_management'))
    ok, msg = backup_service.restore_json_snapshot(payload, current_user)
    flash(msg, 'success' if ok else 'error')
    return redirect(url_for('admin.data_management'))


@admin_bp.route('/data/archive-old', methods=['POST'])
def archive_old_issues_route():
    """Bulk soft-archive resolved/closed issues older than the chosen day threshold."""
    from services import backup_service
    days = request.form.get('days', 90, type=int)
    archived = backup_service.archive_old_issues(days, current_user)
    flash(f'Archived {archived} resolved/closed issue(s) older than {days} days.', 'success')
    return redirect(url_for('admin.data_management'))


# ---------------- APM & System Monitoring ----------------

@admin_bp.route('/monitoring')
def monitoring():
    """Lightweight APM, DB latency, status breakdown, and error monitoring dashboard."""
    from services import monitoring_service, backup_service
    snap = monitoring_service.get_snapshot()
    counts = backup_service.get_table_counts()
    return render_template('admin/monitoring.html', snap=snap, counts=counts)
