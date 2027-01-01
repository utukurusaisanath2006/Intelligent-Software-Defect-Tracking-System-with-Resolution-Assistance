"""Backup export, safe metadata restore, and bulk archival service."""

from datetime import datetime, timedelta, timezone

from extensions import db
from models.activity import Activity
from models.attachment import Attachment
from models.comment import Comment
from models.enterprise import ApprovalRequest, RolePermission, SystemConfigOption
from models.features import Label, OutgoingWebhook, SavedFilter
from models.issue import Issue
from models.project import Project
from models.release import Release
from models.sprint import Sprint
from models.user import User


def get_table_counts():
    """Return row counts across core tables."""
    return {
        'users': User.query.count(),
        'projects': Project.query.count(),
        'issues': Issue.query.count(),
        'issues_archived': Issue.query.filter(Issue.is_archived.is_(True)).count(),
        'comments': Comment.query.count(),
        'attachments': Attachment.query.count(),
        'sprints': Sprint.query.count(),
        'releases': Release.query.count(),
        'labels': Label.query.count(),
        'approvals': ApprovalRequest.query.count(),
        'activities': Activity.query.count(),
        'config_options': SystemConfigOption.query.count(),
        'webhooks': OutgoingWebhook.query.count(),
    }


def export_json_backup():
    """Export a portable JSON backup (explicitly excludes password hashes, TOTP secrets, and webhook secrets)."""
    return {
        'format': 'intellitrack-backup-v1',
        'exported_at': datetime.now(timezone.utc).isoformat(),
        'table_counts': get_table_counts(),
        'users': [
            {
                'id': u.id,
                'username': u.username,
                'email': u.email,
                'first_name': u.first_name,
                'last_name': u.last_name,
                'role': u.role,
                'is_active': bool(u.is_active),
            }
            for u in User.query.order_by(User.id.asc()).all()
        ],
        'projects': [
            {'id': p.id, 'key': p.key, 'name': p.name, 'status': p.status, 'description': p.description}
            for p in Project.query.order_by(Project.id.asc()).all()
        ],
        'labels': [lbl.to_dict() for lbl in Label.query.order_by(Label.id.asc()).all()],
        'sprints': [
            {
                'id': s.id, 'name': s.name, 'project_id': s.project_id, 'status': s.status,
                'start_date': s.start_date.isoformat() if s.start_date else None,
                'end_date': s.end_date.isoformat() if s.end_date else None,
                'goal': s.goal,
            }
            for s in Sprint.query.order_by(Sprint.id.asc()).all()
        ],
        'releases': [
            {
                'id': r.id, 'name': r.name, 'version': r.version, 'project_id': r.project_id,
                'status': r.status, 'release_date': r.release_date.isoformat() if r.release_date else None,
                'description': r.description,
            }
            for r in Release.query.order_by(Release.id.asc()).all()
        ],
        'issues': [i.to_dict() for i in Issue.query.order_by(Issue.id.asc()).all()],
        'comments': [c.to_dict() for c in Comment.query.order_by(Comment.id.asc()).all()],
        'approvals': [a.to_dict() for a in ApprovalRequest.query.order_by(ApprovalRequest.id.asc()).all()],
        'config_options': [o.to_dict() for o in SystemConfigOption.query.order_by(SystemConfigOption.option_group.asc(), SystemConfigOption.sort_order.asc()).all()],
        'role_permissions': [
            {'role': rp.role, 'permission': rp.permission, 'allowed': bool(rp.allowed)}
            for rp in RolePermission.query.order_by(RolePermission.role.asc(), RolePermission.permission.asc()).all()
        ],
        'saved_filters_count': SavedFilter.query.count(),
        'activities_count': Activity.query.count(),
    }


def restore_json_snapshot(payload, actor):
    """
    Safely restore configuration metadata (labels, config options, role permissions)
    from an exported backup JSON without overwriting existing users or append-only audit logs.
    """
    if not isinstance(payload, dict) or payload.get('format') != 'intellitrack-backup-v1':
        return False, 'Invalid backup format (expected intellitrack-backup-v1).'

    restored_labels = 0
    restored_options = 0
    restored_perms = 0

    for item in (payload.get('labels') or []):
        name = Label.normalize_name(item.get('name', ''))
        pid = item.get('project_id')
        if not name:
            continue
        if pid is not None and not db.session.get(Project, pid):
            pid = None
        if not Label.query.filter_by(name=name, project_id=pid).first():
            db.session.add(Label(name=name, color=item.get('color', 'pine'), project_id=pid))
            restored_labels += 1

    for opt in (payload.get('config_options') or []):
        grp = opt.get('option_group')
        key = opt.get('key')
        if grp not in SystemConfigOption.VALID_GROUPS or not key:
            continue
        existing = SystemConfigOption.query.filter_by(option_group=grp, key=key).first()
        if not existing:
            db.session.add(SystemConfigOption(
                option_group=grp,
                key=key[:40],
                label=str(opt.get('label', key))[:80],
                color=str(opt.get('color', 'pine'))[:20],
                sort_order=int(opt.get('sort_order', 0) or 0),
                is_active=bool(opt.get('is_active', True)),
            ))
            restored_options += 1

    for rp in (payload.get('role_permissions') or []):
        role = rp.get('role')
        perm = rp.get('permission')
        if role not in User.VALID_ROLES or role == User.ROLE_ADMIN or not perm:
            continue
        existing = RolePermission.query.filter_by(role=role, permission=perm).first()
        if not existing:
            db.session.add(RolePermission(role=role, permission=perm, allowed=bool(rp.get('allowed', False))))
            restored_perms += 1

    db.session.add(Activity(
        actor_id=actor.id,
        event_type=Activity.EVT_SECURITY_EVENT,
        field_name='backup_restore',
        details=f'Restored metadata: {restored_labels} labels, {restored_options} config options, {restored_perms} permissions.',
    ))
    db.session.commit()
    return True, f'Restored {restored_labels} labels, {restored_options} config options, and {restored_perms} permission rules.'


def archive_old_issues(days, actor):
    """Soft-archive resolved/closed issues older than `days` days."""
    days = max(1, min(int(days or 90), 3650))
    cutoff = datetime.now(timezone.utc).replace(tzinfo=None) - timedelta(days=days)
    now = datetime.now(timezone.utc).replace(tzinfo=None)

    candidates = Issue.query.filter(
        Issue.is_archived.is_(False),
        Issue.status.in_([Issue.STATUS_RESOLVED, Issue.STATUS_CLOSED]),
        Issue.updated_at < cutoff,
    ).all()

    for issue in candidates:
        issue.is_archived = True
        issue.archived_at = now

    if candidates:
        db.session.add(Activity(
            actor_id=actor.id,
            event_type=Activity.EVT_UPDATED,
            field_name='bulk_archive',
            details=f'Bulk archived {len(candidates)} resolved/closed issue(s) older than {days} days.',
        ))
    db.session.commit()
    return len(candidates)
