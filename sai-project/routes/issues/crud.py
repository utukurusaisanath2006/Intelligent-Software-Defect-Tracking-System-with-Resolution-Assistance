"""Issue CRUD and attachment routes."""

import os
from flask import render_template, redirect, url_for, flash, request, abort, current_app
from flask_login import login_required, current_user
from extensions import db
from models.attachment import Attachment
from models.issue import Issue
from models.project import Project, ProjectMembership
from models.sprint import Sprint
from models.user import User
from routes.issues import issues_bp, check_project_access, _issue_or_404, _save_validated_attachment
from routes.issues.assistance import build_issue_detail_context
from services.classification_service import ClassificationService
from services.issue_service import IssueService
from services.storage_service import get_vault_storage


@issues_bp.route('/')
@login_required
def list_issues():
    """Browse, filter, and search issues with server-side pagination."""
    page = request.args.get('page', 1, type=int)
    per_page = current_app.config.get('ITEMS_PER_PAGE', 20)
    sort_by = request.args.get('sort_by', 'created_at')
    sort_dir = request.args.get('sort_dir', 'desc')

    filters = {
        'project_id': request.args.get('project_id'),
        'status': request.args.get('status'),
        'severity': request.args.get('severity'),
        'priority': request.args.get('priority'),
        'issue_type': request.args.get('issue_type'),
        'assignee_id': request.args.get('assignee_id'),
        'reporter_id': request.args.get('reporter_id'),
        'search': request.args.get('q', '').strip(),
    }

    pagination = IssueService.get_issues(
        filters=filters,
        page=page,
        per_page=per_page,
        sort_by=sort_by,
        sort_dir=sort_dir,
        user=current_user,
    )

    if current_user.is_admin:
        projects = Project.query.filter_by(status=Project.STATUS_ACTIVE).all()
        users = User.query.filter_by(is_active=True).all()
    else:
        projects = Project.query.join(ProjectMembership).filter(
            ProjectMembership.user_id == current_user.id,
            Project.status == Project.STATUS_ACTIVE,
        ).all()
        project_ids = [p.id for p in projects]
        users = User.query.join(ProjectMembership).filter(
            ProjectMembership.project_id.in_(project_ids),
            User.is_active == True,
        ).distinct().all()

    return render_template(
        'issues/list.html',
        pagination=pagination,
        issues=pagination.items,
        projects=projects,
        users=users,
        filters=filters,
        sort_by=sort_by,
        sort_dir=sort_dir,
        valid_statuses=Issue.VALID_STATUSES,
        valid_severities=Issue.VALID_SEVERITIES,
        valid_priorities=Issue.VALID_PRIORITIES,
        valid_types=Issue.VALID_TYPES,
        deleted_issue_count=(
            Issue.query.execution_options(include_deleted=True)
            .filter(Issue.deleted_at.isnot(None)).count()
            if current_user.is_admin else 0
        ),
    )


@issues_bp.route('/new', methods=['GET', 'POST'])
@login_required
def create_issue():
    """Report a new defect or request."""
    if current_user.is_admin:
        projects = Project.query.filter_by(status=Project.STATUS_ACTIVE).all()
    else:
        projects = Project.query.join(ProjectMembership).filter(
            ProjectMembership.user_id == current_user.id,
            Project.status == Project.STATUS_ACTIVE,
        ).all()

    if not projects:
        flash('You do not belong to any active project to report issues in.', 'error')
        return redirect(url_for('dashboard.index'))

    if request.method == 'POST':
        project_id = request.form.get('project_id', type=int)
        if not project_id or not check_project_access(project_id):
            flash('Invalid project selection.', 'error')
            return redirect(url_for('issues.create_issue'))

        project = Project.query.get_or_404(project_id)
        title = request.form.get('title', '').strip()
        description = request.form.get('description', '').strip()
        issue_type = request.form.get('issue_type', Issue.TYPE_BUG)

        if not title:
            flash('Issue title is required.', 'error')
            return redirect(url_for('issues.create_issue'))

        classification = ClassificationService.classify_issue(
            title=title,
            description=description,
            component=request.form.get('component', ''),
            issue_type=issue_type,
        )

        category = request.form.get('category') or classification['suggested_category']
        if current_user.is_reporter:
            severity = classification['suggested_severity']
            priority = classification['suggested_priority']
        else:
            severity = request.form.get('severity') or classification['suggested_severity']
            priority = request.form.get('priority') or classification['suggested_priority']

        data = {
            'title': title,
            'description': description,
            'issue_type': issue_type,
            'category': category,
            'severity': severity,
            'predicted_severity': classification['suggested_severity'],
            'priority': priority,
            'component': request.form.get('component', '').strip(),
            'environment': request.form.get('environment', '').strip(),
        }

        issue = IssueService.create_issue(data, reporter=current_user, project=project)

        manual_assignee = None

        # Admin can manually assign non-critical issues.
        if current_user.is_admin and severity != Issue.SEV_CRITICAL:
            assignee_id = request.form.get('assignee_id', type=int)

            if assignee_id:
                candidate = User.query.filter(
                    User.id == assignee_id,
                    User.role == User.ROLE_DEVELOPER,
                    User.is_active == True,
                ).first()

                if candidate and candidate.has_project_access(project.id):
                    manual_assignee = candidate
                    IssueService.assign_issue(
                        issue, manual_assignee, actor=current_user
                    )

        # Only critical issues are automatically assigned.
        auto_assigned = None

        if severity == Issue.SEV_CRITICAL and current_app.config.get('AUTO_ASSIGN', True):
            from services.assignment_service import AssignmentService
            auto_assigned = AssignmentService.auto_assign(
                issue, actor=current_user
            )

        # Notify admins when a non-critical issue needs assignment.
        if not issue.assignee_id and severity != Issue.SEV_CRITICAL:
            from services.notification_service import NotificationService

            NotificationService.notify_admins_issue_needs_assignment(
                issue, actor=current_user
            )


        from services.notification_service import NotificationService
        NotificationService.email_admins_ticket_raised(issue, current_user)

        file = request.files.get('attachment')
        if file and file.filename:
            attachment, upload_err = _save_validated_attachment(issue, file)
            if upload_err:
                flash(upload_err, 'error')

        if auto_assigned:
            flash(
                f'Issue {issue.issue_key} was created, classified as {issue.severity} / {issue.priority} '
                f'and assigned to {auto_assigned["user"].full_name}.',
                'success',
            )
        else:
            flash(f'Issue {issue.issue_key} was created successfully.', 'success')
        return redirect(url_for('issues.view_issue', key=issue.issue_key))

    project_ids = [p.id for p in projects]
    assignable_users = User.query.join(ProjectMembership).filter(
        ProjectMembership.project_id.in_(project_ids),
        User.role.in_([User.ROLE_DEVELOPER, User.ROLE_ADMIN]),
        User.is_active == True,
    ).distinct().order_by(User.first_name.asc()).all() if project_ids else []

    return render_template(
        'issues/create.html',
        projects=projects,
        assignable_users=assignable_users,
        valid_types=Issue.VALID_TYPES,
        valid_severities=Issue.VALID_SEVERITIES,
        valid_priorities=Issue.VALID_PRIORITIES,
        valid_categories=Issue.VALID_CATEGORIES,
    )


@issues_bp.route('/<key>')
@login_required
def view_issue(key):
    """View issue details, reproduction steps, activity, comments, and suggestions."""
    issue = _issue_or_404(key)
    ctx = build_issue_detail_context(issue)
    return render_template('issues/detail.html', **ctx)


@issues_bp.route('/<key>/update', methods=['POST'])
@login_required
def update_issue(key):
    """Update issue metadata, root cause, and resolution details."""
    issue = _issue_or_404(key)

    can_edit = (
        current_user.is_admin or
        current_user.id == issue.assignee_id or
        current_user.id == issue.reporter_id
    )
    if not can_edit:
        abort(403)

    data = {
        'title': request.form.get('title', issue.title),
        'description': request.form.get('description', issue.description),
        'severity': request.form.get('severity', issue.severity),
        'priority': request.form.get('priority', issue.priority),
        'category': request.form.get('category', issue.category),
        'component': request.form.get('component', issue.component),
        'environment': request.form.get('environment', issue.environment),
        'steps_to_reproduce': request.form.get('steps_to_reproduce', issue.steps_to_reproduce),
        'expected_result': request.form.get('expected_result', issue.expected_result),
        'actual_result': request.form.get('actual_result', issue.actual_result),
        'root_cause': request.form.get('root_cause', issue.root_cause),
        'resolution_notes': request.form.get('resolution_notes', issue.resolution_notes),
    }

    if current_user.is_reporter:
        data['severity'] = issue.severity
        data['priority'] = issue.priority
        data['root_cause'] = issue.root_cause
        data['resolution_notes'] = issue.resolution_notes
    else:
        sprint_id = request.form.get('sprint_id', type=int)
        if sprint_id != issue.sprint_id:
            if sprint_id:
                sprint = Sprint.query.filter_by(id=sprint_id, project_id=issue.project_id).first()
                if not sprint:
                    flash('Selected sprint does not belong to this project.', 'error')
                    return redirect(url_for('issues.view_issue', key=key))
                issue.sprint_id = sprint.id
            else:
                issue.sprint_id = None

    IssueService.update_issue(issue, data, user=current_user)
    flash('Issue details updated successfully.', 'success')
    return redirect(url_for('issues.view_issue', key=key))


@issues_bp.route('/<key>/attachment', methods=['POST'])
@login_required
def upload_attachment(key):
    """Upload screenshot or error log attachment."""
    issue = _issue_or_404(key)

    file = request.files.get('file')
    if not file or not file.filename:
        flash('No file was selected for upload.', 'error')
        return redirect(url_for('issues.view_issue', key=key))

    attachment, upload_err = _save_validated_attachment(issue, file)
    if upload_err:
        flash(upload_err, 'error')
        return redirect(url_for('issues.view_issue', key=key))

    flash(f'Attachment {attachment.original_filename} uploaded successfully.', 'success')
    return redirect(url_for('issues.view_issue', key=key))


@issues_bp.route('/<key>/attachments/<int:attachment_id>/download', methods=['GET'])
@login_required
def download_attachment(key, attachment_id):
    """Securely download an attachment after verifying project and issue access."""
    issue = _issue_or_404(key)

    attachment = Attachment.query.filter_by(id=attachment_id, issue_id=issue.id).first()
    if not attachment:
        abort(404)

    stored_name = attachment.stored_filename
    if not stored_name or '..' in stored_name or '/' in stored_name or '\\' in stored_name:
        abort(400)

    safe_stored_name = os.path.basename(stored_name)
    if safe_stored_name != stored_name:
        abort(400)

    storage = get_vault_storage(current_app.config)
    legacy_folder = os.path.join(current_app.root_path, 'static', 'uploads')
    response = storage.send_download(
        stored_filename=safe_stored_name,
        original_filename=attachment.original_filename,
        content_type=attachment.content_type,
        fallback_folder=legacy_folder,
    )
    if response is None:
        abort(404)
    return response
