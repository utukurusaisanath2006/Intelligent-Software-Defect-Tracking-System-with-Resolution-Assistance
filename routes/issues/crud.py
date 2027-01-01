"""Issue CRUD and attachment routes."""

import os
from datetime import datetime
from flask import render_template, redirect, url_for, flash, request, abort, current_app
from flask_login import login_required, current_user
from extensions import db
from models.attachment import Attachment
from models.features import Label, SavedFilter, LABEL_COLOR_KEYS
from models.issue import Issue
from models.project import Project, ProjectMembership
from models.sprint import Sprint
from models.user import User
from routes.issues import issues_bp, check_project_access, _issue_or_404, _save_validated_attachment
from routes.issues.assistance import build_issue_detail_context
from services.classification_service import ClassificationService
from services.issue_service import IssueService
from services.storage_service import get_vault_storage


def _parse_due_date(raw_val):
    if not raw_val:
        return None
    try:
        return datetime.strptime(raw_val.strip(), '%Y-%m-%d').date()
    except ValueError:
        return None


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
        'label_id': request.args.get('label_id'),
        'due_state': request.args.get('due_state'),
        'show_archived': request.args.get('show_archived') in ('1', 'true', 'on'),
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

    saved_filters = SavedFilter.query.filter_by(user_id=current_user.id).order_by(SavedFilter.created_at.desc()).all()
    recently_viewed = IssueService.get_recently_viewed(current_user, limit=6)
    accessible_project_ids = [p.id for p in projects]
    labels = Label.query.filter(
        db.or_(Label.project_id.is_(None), Label.project_id.in_(accessible_project_ids))
    ).order_by(Label.name.asc()).all() if accessible_project_ids else Label.query.filter(Label.project_id.is_(None)).all()

    return render_template(
        'issues/list.html',
        pagination=pagination,
        issues=pagination.items,
        projects=projects,
        users=users,
        filters=filters,
        sort_by=sort_by,
        sort_dir=sort_dir,
        saved_filters=saved_filters,
        recently_viewed=recently_viewed,
        labels=labels,
        label_colors=LABEL_COLOR_KEYS,
        valid_statuses=Issue.VALID_STATUSES,
        valid_severities=Issue.VALID_SEVERITIES,
        valid_priorities=Issue.VALID_PRIORITIES,
        valid_types=Issue.VALID_TYPES,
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

        parent_id_raw = request.form.get('parent_id', type=int)
        valid_parent_id = None
        if parent_id_raw:
            parent_issue = db.session.get(Issue, parent_id_raw)
            if parent_issue and parent_issue.project_id == project.id:
                valid_parent_id = parent_issue.id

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
            'browser': request.form.get('browser', '').strip()[:100],
            'os_info': request.form.get('os_info', '').strip()[:100],
            'app_version': request.form.get('app_version', '').strip()[:60],
            'due_date': _parse_due_date(request.form.get('due_date')),
            'parent_id': valid_parent_id,
            'steps_to_reproduce': request.form.get('steps_to_reproduce', '').strip(),
            'expected_result': request.form.get('expected_result', '').strip(),
            'actual_result': request.form.get('actual_result', '').strip(),
        }

        issue = IssueService.create_issue(data, reporter=current_user, project=project)

        label_ids = [int(lid) for lid in request.form.getlist('label_ids') if str(lid).isdigit()]
        if label_ids:
            chosen = Label.query.filter(
                Label.id.in_(label_ids),
                db.or_(Label.project_id.is_(None), Label.project_id == project.id),
            ).all()
            for lbl in chosen:
                if lbl not in issue.labels:
                    issue.labels.append(lbl)
            db.session.commit()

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

    labels = Label.query.filter(
        db.or_(Label.project_id.is_(None), Label.project_id.in_(project_ids))
    ).order_by(Label.name.asc()).all() if project_ids else []

    parent_candidates = Issue.query.filter(
        Issue.project_id.in_(project_ids),
        Issue.is_archived.is_(False),
        Issue.issue_type.in_([Issue.TYPE_EPIC, Issue.TYPE_STORY, Issue.TYPE_FEATURE, Issue.TYPE_TASK]),
    ).order_by(Issue.created_at.desc()).limit(50).all() if project_ids else []

    return render_template(
        'issues/create.html',
        projects=projects,
        assignable_users=assignable_users,
        labels=labels,
        parent_candidates=parent_candidates,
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
    IssueService.record_recently_viewed(current_user, issue)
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
        'browser': request.form.get('browser', issue.browser or ''),
        'os_info': request.form.get('os_info', issue.os_info or ''),
        'app_version': request.form.get('app_version', issue.app_version or ''),
        'steps_to_reproduce': request.form.get('steps_to_reproduce', issue.steps_to_reproduce),
        'expected_result': request.form.get('expected_result', issue.expected_result),
        'actual_result': request.form.get('actual_result', issue.actual_result),
        'root_cause': request.form.get('root_cause', issue.root_cause),
        'resolution_notes': request.form.get('resolution_notes', issue.resolution_notes),
    }

    if not current_user.is_reporter and 'due_date' in request.form:
        raw_due = request.form.get('due_date', '').strip()
        data['due_date'] = _parse_due_date(raw_due) if raw_due else None

    if not current_user.is_reporter and 'parent_id' in request.form:
        pid_raw = request.form.get('parent_id', type=int)
        if not pid_raw:
            data['parent_id'] = None
        else:
            cand = db.session.get(Issue, pid_raw)
            if cand and cand.id != issue.id and cand.project_id == issue.project_id:
                data['parent_id'] = cand.id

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


@issues_bp.route('/<key>/archive', methods=['POST'])
@login_required
def archive_issue(key):
    """Soft-archive an issue (admin, assignee, or reporter)."""
    issue = _issue_or_404(key)
    if not (current_user.is_admin or current_user.id in (issue.assignee_id, issue.reporter_id)):
        abort(403)
    IssueService.archive_issue(issue, current_user)
    flash(f'Issue {issue.issue_key} archived.', 'success')
    return redirect(url_for('issues.list_issues'))


@issues_bp.route('/<key>/restore', methods=['POST'])
@login_required
def restore_issue(key):
    """Restore an archived issue."""
    issue = _issue_or_404(key)
    if not (current_user.is_admin or current_user.id in (issue.assignee_id, issue.reporter_id)):
        abort(403)
    IssueService.restore_issue(issue, current_user)
    flash(f'Issue {issue.issue_key} restored.', 'success')
    return redirect(url_for('issues.view_issue', key=issue.issue_key))


@issues_bp.route('/<key>/delete', methods=['POST'])
@login_required
def delete_issue(key):
    """Delete (soft-archive & close) an issue while preserving the append-only audit trail (admin only)."""
    if not current_user.is_admin:
        abort(403)
    issue = _issue_or_404(key)
    issue_key = issue.issue_key
    IssueService.archive_issue(issue, current_user)
    issue.status = Issue.STATUS_CLOSED
    db.session.commit()
    flash(f'Issue {issue_key} removed from active queues and closed (audit log preserved).', 'success')
    return redirect(url_for('issues.list_issues'))


@issues_bp.route('/<key>/merge', methods=['POST'])
@login_required
def merge_issue(key):
    """Merge this duplicate issue into a canonical target issue key."""
    if not (current_user.is_admin or current_user.is_developer):
        abort(403)
    duplicate = _issue_or_404(key)
    target_key = request.form.get('target_key', '').strip().upper()
    target = IssueService.get_issue_by_key(target_key)
    if not target:
        flash(f'Target issue "{target_key}" not found.', 'error')
        return redirect(url_for('issues.view_issue', key=key))
    ok, msg = IssueService.merge_duplicate(duplicate, target, current_user)
    flash(msg, 'success' if ok else 'error')
    return redirect(url_for('issues.view_issue', key=target.issue_key if ok else duplicate.issue_key))


@issues_bp.route('/<key>/labels', methods=['POST'])
@login_required
def attach_label(key):
    """Attach an existing or newly created label to an issue."""
    if current_user.is_reporter:
        abort(403)
    issue = _issue_or_404(key)
    label_id = request.form.get('label_id', type=int)
    new_name = Label.normalize_name(request.form.get('new_label_name', ''))
    color = request.form.get('color', 'pine').strip()
    if color not in LABEL_COLOR_KEYS:
        color = 'pine'

    label = None
    if label_id:
        label = db.session.get(Label, label_id)
        if label and label.project_id is not None and label.project_id != issue.project_id:
            label = None
    elif new_name:
        label = Label.query.filter_by(name=new_name, project_id=issue.project_id).first()
        if not label:
            label = Label(name=new_name, color=color, project_id=issue.project_id)
            db.session.add(label)
            db.session.flush()

    if not label:
        flash('Please select or enter a valid label name.', 'error')
        return redirect(url_for('issues.view_issue', key=key))

    if label not in issue.labels:
        issue.labels.append(label)
        db.session.commit()
        flash(f'Label "{label.name}" added.', 'success')
    return redirect(url_for('issues.view_issue', key=key))


@issues_bp.route('/<key>/labels/<int:label_id>/remove', methods=['POST'])
@login_required
def detach_label(key, label_id):
    """Remove a label from an issue."""
    if current_user.is_reporter:
        abort(403)
    issue = _issue_or_404(key)
    label = db.session.get(Label, label_id)
    if label and label in issue.labels:
        issue.labels.remove(label)
        db.session.commit()
        flash(f'Label "{label.name}" removed.', 'success')
    return redirect(url_for('issues.view_issue', key=key))


@issues_bp.route('/filters/save', methods=['POST'])
@login_required
def save_filter():
    """Save the current issue list filter query string for quick reuse."""
    name = request.form.get('name', '').strip()[:80]
    qs = request.form.get('query_string', '').strip()[:500]
    if not name:
        flash('Filter name is required.', 'error')
        return redirect(url_for('issues.list_issues'))
    sf = SavedFilter(user_id=current_user.id, name=name, query_string=qs.lstrip('?'))
    db.session.add(sf)
    db.session.commit()
    flash(f'Saved filter "{name}".', 'success')
    return redirect(url_for('issues.list_issues') + (f'?{sf.query_string}' if sf.query_string else ''))


@issues_bp.route('/filters/<int:filter_id>/delete', methods=['POST'])
@login_required
def delete_filter(filter_id):
    """Delete a user's saved filter."""
    sf = SavedFilter.query.filter_by(id=filter_id, user_id=current_user.id).first_or_404()
    db.session.delete(sf)
    db.session.commit()
    flash(f'Removed saved filter "{sf.name}".', 'success')
    return redirect(url_for('issues.list_issues'))
