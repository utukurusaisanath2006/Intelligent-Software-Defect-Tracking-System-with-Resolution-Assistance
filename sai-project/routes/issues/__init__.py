"""Issue management blueprint package: CRUD, workflow/transfers, and resolution assistance."""

import os
from werkzeug.utils import secure_filename
from flask import Blueprint, abort, current_app, request
from flask_login import current_user
from extensions import db
from models.attachment import Attachment
from models.project import ProjectMembership
from services.issue_service import IssueService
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


def _issue_or_404(key):
    """Fetch issue by key or abort with 404/403."""
    issue = IssueService.get_issue_by_key(key)
    if not issue:
        abort(404)
    if not check_project_access(issue.project_id):
        abort(403)
    return issue


def _transfer_request_or_404(issue, req_id):
    """Fetch transfer request belonging to issue or abort with 404."""
    from models.assignment import TransferRequest
    req = db.session.get(TransferRequest, req_id)
    if not req or req.issue_id != issue.id:
        abort(404)
    return req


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
            if header.startswith((b'MZ', b'\x7fELF', b'\xca\xfe\xba\xbe', b'#!/bin/', b'<?php')):
                return False
            if ext in signatures:
                return any(header.startswith(sig) for sig in signatures[ext])
            return True
    except Exception:
        return False


def _save_validated_attachment(issue, file):
    """Validate extension, magic bytes, ClamAV scan, strip image EXIF, and store in secure vault."""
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


from routes.issues import crud, workflow, assistance, features  # noqa: E402, F401
