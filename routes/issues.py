"""Issue management routes: listing, creation, details, transitions, and collaboration."""

import os
from werkzeug.utils import secure_filename
from flask import Blueprint, render_template, redirect, url_for, flash, request, abort, jsonify, current_app, send_from_directory
from flask_login import login_required, current_user
from extensions import db
from models.issue import Issue
from models.project import Project, ProjectMembership
from models.user import User
from models.comment import Comment
from models.attachment import Attachment
from models.sprint import Sprint
from models.release import Release
from services.issue_service import IssueService
from services.workflow_service import WorkflowService
from services.classification_service import ClassificationService
from services.resolution_assistant import ResolutionAssistant
from services.notification_service import NotificationService
from services.security_service import strip_image_exif, scan_file_with_clamav
from services.storage_service import get_vault_storage

issues_bp = Blueprint('issues', __name__)


def check_project_access(project_id):
    """Enforce project-level access control."""
    if current_user.is_admin:
        return True
    return ProjectMembership.query.filter_by(
        user_id=current_user.id, project_id=project_id
    ).first() is not None


def validate_magic_bytes(file_path, ext):
    """Inspect file header magic bytes to verify content matches claimed extension and block executables."""
    signatures = {
        'png': [b'\x89PNG\r\n\x1a\n'],
        'jpg': [b'\xff\xd8\xff'],
        'jpeg': [b'\xff\xd8\xff'],
        'gif': [b'GIF87a', b'GIF89a'],
        'pdf': [b'%PDF-'],
        'zip': [b'PK\x03\x04'],
    }
    try:
        with open(file_path, 'rb') as f:
            header = f.read(32)
            # Block executable binaries and dangerous scripts disguised as uploads
            if header.startswith((b'MZ', b'\x7fELF', b'\xca\xfe\xba\xbe', b'#!/bin/', b'<?php')):
                return False
            if ext in signatures:
                return any(header.startswith(sig) for sig in signatures[ext])
            return True
    except Exception:
        return False


def _save_validated_attachment(issue, file):
    """Validate extension, magic bytes, ClamAV scan, strip image EXIF, and store in secure vault.

    Returns (attachment: Attachment | None, error_message: str | None).
    """
    filename = secure_filename(file.filename)
    ext = filename.rsplit('.', 1)[1].lower() if '.' in filename else ''
    if ext not in current_app.config['ALLOWED_EXTENSIONS']:
        return None, f'File type .{ext} is not allowed. Supported: {", ".join(current_app.config["ALLOWED_EXTENSIONS"])}'

    unique_name = f"{issue.issue_key}_{int(issue.created_at.timestamp())}_{filename}"
    dest = os.path.join(current_app.config['UPLOAD_FOLDER'], unique_name)
    file.save(dest)

    if not validate_magic_bytes(dest, ext):
        try:
            os.remove(dest)
        except OSError:
            pass
        current_app.logger.warning(f"Security Alert: Disguised or executable file upload rejected: {filename} from ip={request.remote_addr}")
        return None, 'Upload rejected: File content does not match its declared format or contains disallowed binary content.'

    is_clean, scan_msg = scan_file_with_clamav(dest)
    if not is_clean:
        try:
            os.remove(dest)
        except OSError:
            pass
        return None, scan_msg

    if current_app.config.get('STRIP_IMAGE_EXIF', True):
        strip_image_exif(dest, ext)

    file_size = os.path.getsize(dest)
    storage = get_vault_storage(current_app.config)
    stored_key = storage.save_local_file(dest, unique_name)

    attachment = Attachment(
        issue_id=issue.id,
        uploader_id=current_user.id,
        stored_filename=stored_key,
        original_filename=filename,
        content_type=file.content_type or 'application/octet-stream',
        file_size=file_size,
    )
    db.session.add(attachment)
    db.session.commit()
    return attachment, None


def _save_validated_attachment(issue, file):
    """Validate extension, magic bytes, ClamAV scan, strip image EXIF, and store in secure vault.

    Returns (attachment: Attachment | None, error_message: str | None).
    """
    filename = secure_filename(file.filename)
    ext = filename.rsplit('.', 1)[1].lower() if '.' in filename else ''
    if ext not in current_app.config['ALLOWED_EXTENSIONS']:
        return None, f'File type .{ext} is not allowed. Supported: {", ".join(current_app.config["ALLOWED_EXTENSIONS"])}'

    unique_name = f"{issue.issue_key}_{int(issue.created_at.timestamp())}_{filename}"
    dest = os.path.join(current_app.config['UPLOAD_FOLDER'], unique_name)
    file.save(dest)

    if not validate_magic_bytes(dest, ext):
        try:
            os.remove(dest)
        except OSError:
            pass
        current_app.logger.warning(f"Security Alert: Disguised or executable file upload rejected: {filename} from ip={request.remote_addr}")
        return None, 'Upload rejected: File content does not match its declared format or contains disallowed binary content.'

    is_clean, scan_msg = scan_file_with_clamav(dest)
    if not is_clean:
        try:
            os.remove(dest)
        except OSError:
            pass
        return None, scan_msg

    if current_app.config.get('STRIP_IMAGE_EXIF', True):
        strip_image_exif(dest, ext)

    file_size = os.path.getsize(dest)
    storage = get_vault_storage(current_app.config)
    stored_key = storage.save_local_file(dest, unique_name)

    attachment = Attachment(
        issue_id=issue.id,
        uploader_id=current_user.id,
        stored_filename=stored_key,
        original_filename=filename,
        content_type=file.content_type or 'application/octet-stream',
        file_size=file_size,
    )
    db.session.add(attachment)
    db.session.commit()
    return attachment, None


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
        user=current_user
    )

    # Get dropdown options
    if current_user.is_admin:
        projects = Project.query.filter_by(status=Project.STATUS_ACTIVE).all()
        users = User.query.filter_by(is_active=True).all()
    else:
        projects = Project.query.join(ProjectMembership).filter(
            ProjectMembership.user_id == current_user.id,
            Project.status == Project.STATUS_ACTIVE
        ).all()
        project_ids = [p.id for p in projects]
        users = User.query.join(ProjectMembership).filter(
            ProjectMembership.project_id.in_(project_ids),
            User.is_active == True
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
    )


@issues_bp.route('/new', methods=['GET', 'POST'])
@login_required
def create_issue():
    """Report a new defect or request."""
    # Accessible projects
    if current_user.is_admin:
        projects = Project.query.filter_by(status=Project.STATUS_ACTIVE).all()
    else:
        projects = Project.query.join(ProjectMembership).filter(
            ProjectMembership.user_id == current_user.id,
            Project.status == Project.STATUS_ACTIVE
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

        # Run classification recommendation if fields are omitted
        classification = ClassificationService.classify_issue(
            title=title,
            description=description,
            component=request.form.get('component', ''),
            issue_type=issue_type
        )

        category = request.form.get('category') or classification['suggested_category']
        if current_user.is_reporter:
            # Reporters describe the problem; severity and priority are always classified.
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
            'steps_to_reproduce': request.form.get('steps_to_reproduce', '').strip(),
            'expected_result': request.form.get('expected_result', '').strip(),
            'actual_result': request.form.get('actual_result', '').strip(),
        }

        issue = IssueService.create_issue(data, reporter=current_user, project=project)

        manual_assignee = None
        if not current_user.is_reporter:
            assignee_id = request.form.get('assignee_id', type=int)
            if assignee_id:
                candidate = User.query.filter(
                    User.id == assignee_id,
                    User.role.in_([User.ROLE_DEVELOPER, User.ROLE_ADMIN]),
                    User.is_active == True,
                ).first()
                if candidate and candidate.has_project_access(project.id):
                    manual_assignee = candidate
                    IssueService.assign_issue(issue, manual_assignee, actor=current_user)

        auto_assigned = None
        if not manual_assignee and current_app.config.get('AUTO_ASSIGN', True):
            from services.assignment_service import AssignmentService
            auto_assigned = AssignmentService.auto_assign(issue, actor=current_user)

        # Handle file attachment if provided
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
    issue = IssueService.get_issue_by_key(key)
    if not issue:
        abort(404)

    if not check_project_access(issue.project_id):
        abort(403)

    # Available workflow transitions for current user
    available_transitions = WorkflowService.get_available_transitions(issue, current_user)

    # Resolution assistance
    suggestions = ResolutionAssistant.get_suggestions(issue)

    # Assignable users (developers & admins in project)
    from services.transfer_service import TransferService
    assignable_users = User.query.join(ProjectMembership).filter(
        ProjectMembership.project_id == issue.project_id,
        User.role.in_(['developer', 'admin']),
        User.is_active == True
    ).order_by(User.first_name.asc()).all()

    # Active sprints for assignment if applicable
    sprints = Sprint.query.filter_by(
        project_id=issue.project_id,
        status=Sprint.STATUS_ACTIVE
    ).all()

    # Releases for this project
    releases = Release.query.filter_by(
        project_id=issue.project_id
    ).order_by(Release.created_at.desc()).all()

    return render_template(
        'issues/detail.html',
        issue=issue,
        available_transitions=available_transitions,
        suggestions=suggestions,
        assignable_users=assignable_users,
        assignment_lock=TransferService.lock_for(issue),
        pending_transfer=TransferService.pending_for(issue),
        transfer_targets=TransferService.transfer_targets(issue),
        project_developers=TransferService.project_developers(issue.project_id),
        sprints=sprints,
        releases=releases,
        valid_statuses=Issue.VALID_STATUSES,
        valid_severities=Issue.VALID_SEVERITIES,
        valid_priorities=Issue.VALID_PRIORITIES,
        valid_categories=Issue.VALID_CATEGORIES,
    )


@issues_bp.route('/<key>/transition', methods=['POST'])
@login_required
def transition_issue(key):
    """Execute a workflow status transition."""
    issue = IssueService.get_issue_by_key(key)
    if not issue:
        abort(404)

    if not check_project_access(issue.project_id):
        abort(403)

    target_status = request.form.get('target_status')
    notes = request.form.get('notes', '').strip()

    success, message = WorkflowService.transition_issue(
        issue=issue,
        new_status=target_status,
        user=current_user,
        notes=notes
    )

    if success:
        flash(message, 'success')
    else:
        flash(message, 'error')

    return redirect(url_for('issues.view_issue', key=key))


@issues_bp.route('/<key>/comment', methods=['POST'])
@login_required
def add_comment(key):
    """Add a collaborative discussion comment."""
    issue = IssueService.get_issue_by_key(key)
    if not issue:
        abort(404)

    if not check_project_access(issue.project_id):
        abort(403)

    body = request.form.get('body', '').strip()
    if not body:
        flash('Comment cannot be empty.', 'error')
        return redirect(url_for('issues.view_issue', key=key))

    comment = Comment(
        issue_id=issue.id,
        author_id=current_user.id,
        body=body
    )
    db.session.add(comment)
    db.session.commit()

    NotificationService.notify_comment_added(issue, comment, current_user)
    flash('Comment added.', 'success')
    return redirect(url_for('issues.view_issue', key=key))


@issues_bp.route('/<key>/assign', methods=['POST'])
@login_required
def assign_issue(key):
    """Assign or reassign an issue."""
    issue = IssueService.get_issue_by_key(key)
    if not issue:
        abort(404)

    if not check_project_access(issue.project_id):
        abort(403)

    # Permission check: admin or developer in project
    if not current_user.is_admin and not current_user.is_developer:
        abort(403)

    assignee_id = request.form.get('assignee_id', type=int)
    assignee = db.session.get(User, assignee_id) if assignee_id else None

    from services.transfer_service import TransferService, AssignmentControlError
    try:
        if current_user.is_admin:
            TransferService.admin_assign(issue, assignee, current_user)
        elif assignee is not None and assignee.id == current_user.id:
            TransferService.take(issue, current_user)
        else:
            raise AssignmentControlError(
                'Developers cannot reassign issues directly. The assignee can send a transfer request instead.')
    except AssignmentControlError as e:
        flash(str(e), 'error')
        return redirect(url_for('issues.view_issue', key=key))

    flash(f'Issue assigned to {assignee.full_name if assignee else "Unassigned"}.', 'success')
    return redirect(url_for('issues.view_issue', key=key))


def _issue_or_404(key):
    issue = IssueService.get_issue_by_key(key)
    if not issue:
        abort(404)
    if not check_project_access(issue.project_id):
        abort(403)
    return issue


def _transfer_request_or_404(issue, req_id):
    from models.assignment import TransferRequest
    req = db.session.get(TransferRequest, req_id)
    if not req or req.issue_id != issue.id:
        abort(404)
    return req


@issues_bp.route('/<key>/force-assign', methods=['POST'])
@login_required
def force_assign(key):
    """Admin: assign and lock, so the developer has to work on it themselves."""
    issue = _issue_or_404(key)
    if not current_user.is_admin:
        abort(403)
    from services.transfer_service import TransferService, AssignmentControlError
    assignee_id = request.form.get('assignee_id', type=int)
    assignee = db.session.get(User, assignee_id) if assignee_id else None
    try:
        TransferService.force_assign(issue, assignee, current_user, request.form.get('reason', ''))
        flash(f'{issue.issue_key} force-assigned to {assignee.full_name}. They cannot transfer it.', 'success')
    except AssignmentControlError as e:
        flash(str(e), 'error')
    return redirect(url_for('issues.view_issue', key=key))


@issues_bp.route('/<key>/unlock', methods=['POST'])
@login_required
def unlock_assignment(key):
    """Admin: remove the assignment lock."""
    issue = _issue_or_404(key)
    if not current_user.is_admin:
        abort(403)
    from services.transfer_service import TransferService, AssignmentControlError
    try:
        TransferService.unlock(issue, current_user)
        flash('Assignment lock removed.', 'success')
    except AssignmentControlError as e:
        flash(str(e), 'error')
    return redirect(url_for('issues.view_issue', key=key))


@issues_bp.route('/<key>/transfer', methods=['POST'])
@login_required
def request_transfer(key):
    """Assignee asks another developer to take the issue over."""
    issue = _issue_or_404(key)
    from services.transfer_service import TransferService, AssignmentControlError
    target_id = request.form.get('to_user_id', type=int)
    target = db.session.get(User, target_id) if target_id else None
    try:
        TransferService.request_transfer(issue, current_user, target, request.form.get('reason', ''))
        flash(f'Transfer request sent to {target.full_name}.', 'success')
    except AssignmentControlError as e:
        flash(str(e), 'error')
    return redirect(url_for('issues.view_issue', key=key))


@issues_bp.route('/<key>/request-handover', methods=['POST'])
@login_required
def request_handover(key):
    """A developer asks the current assignee to hand the issue over to them."""
    issue = _issue_or_404(key)
    from services.transfer_service import TransferService, AssignmentControlError
    try:
        TransferService.request_handover(issue, current_user, request.form.get('reason', ''))
        flash(f'Request sent to {issue.assignee.full_name}.', 'success')
    except AssignmentControlError as e:
        flash(str(e), 'error')
    return redirect(url_for('issues.view_issue', key=key))


@issues_bp.route('/<key>/transfer/<int:req_id>/<action>', methods=['POST'])
@login_required
def respond_transfer(key, req_id, action):
    """Accept, decline or cancel a transfer request."""
    issue = _issue_or_404(key)
    req = _transfer_request_or_404(issue, req_id)
    from services.transfer_service import TransferService, AssignmentControlError
    try:
        if action == 'accept':
            TransferService.accept(req, current_user)
            if req.is_claim:
                flash(f'{issue.issue_key} handed over to {req.from_user.full_name}.', 'success')
            else:
                flash(f'You now own {issue.issue_key}.', 'success')
        elif action == 'decline':
            TransferService.decline(req, current_user, request.form.get('note', ''))
            flash('Transfer declined.', 'success')
        elif action == 'cancel':
            TransferService.cancel(req, current_user)
            flash('Transfer request cancelled.', 'success')
        else:
            abort(404)
    except AssignmentControlError as e:
        flash(str(e), 'error')
    return redirect(url_for('issues.view_issue', key=key))


@issues_bp.route('/<key>/assign-release', methods=['POST'])
@login_required
def assign_release(key):
    """Assign or unassign an issue to/from a release."""
    issue = IssueService.get_issue_by_key(key)
    if not issue:
        abort(404)

    if not check_project_access(issue.project_id):
        abort(403)

    if not current_user.is_admin and not current_user.is_developer:
        abort(403)

    release_id = request.form.get('release_id', type=int)
    if release_id:
        release = db.session.get(Release, release_id)
        if release and release.project_id == issue.project_id:
            issue.release_id = release.id
            db.session.commit()
            flash(f'Issue assigned to release {release.name}.', 'success')
        else:
            flash('Invalid release selected.', 'error')
    else:
        issue.release_id = None
        db.session.commit()
        flash('Issue removed from release.', 'success')

    return redirect(url_for('issues.view_issue', key=key))


@issues_bp.route('/<key>/update', methods=['POST'])
@login_required
def update_issue(key):
    """Update issue metadata, root cause, and resolution details."""
    issue = IssueService.get_issue_by_key(key)
    if not issue:
        abort(404)

    if not check_project_access(issue.project_id):
        abort(403)

    # Permission check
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
        # Severity and priority are set by classification and triage, not by the reporter.
        data['severity'] = issue.severity
        data['priority'] = issue.priority

    sprint_id = request.form.get('sprint_id', type=int)
    if sprint_id != issue.sprint_id:
        issue.sprint_id = sprint_id if sprint_id else None

    issue, changes = IssueService.update_issue(issue, data, user=current_user)
    flash('Issue details updated successfully.', 'success')
    return redirect(url_for('issues.view_issue', key=key))


@issues_bp.route('/<key>/attachment', methods=['POST'])
@login_required
def upload_attachment(key):
    """Upload screenshot or error log attachment."""
    issue = IssueService.get_issue_by_key(key)
    if not issue:
        abort(404)

    if not check_project_access(issue.project_id):
        abort(403)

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
    issue = IssueService.get_issue_by_key(key)
    if not issue:
        abort(404)

    if not check_project_access(issue.project_id):
        abort(403)

    # Validate file access strictly using database records
    attachment = Attachment.query.filter_by(id=attachment_id, issue_id=issue.id).first()
    if not attachment:
        abort(404)

    # Prevent path traversal and filename manipulation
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
