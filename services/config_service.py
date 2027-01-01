"""System configuration & role permission matrix seeding/query helpers."""

from extensions import db
from models.enterprise import (
    DEFAULT_PERMISSION_MATRIX,
    PERMISSION_KEYS,
    RolePermission,
    SystemConfigOption,
)
from models.issue import Issue


def ensure_default_config_options():
    """Seed default categories, severities, priorities, and workflow statuses if missing."""
    defaults = {
        'category': [(c, c.replace('_', ' / ').title(), 'slate') for c in Issue.VALID_CATEGORIES],
        'severity': [
            ('critical', 'Critical', 'red'),
            ('major', 'Major', 'amber'),
            ('minor', 'Minor', 'blue'),
            ('trivial', 'Trivial', 'slate'),
        ],
        'priority': [
            ('urgent', 'Urgent', 'red'),
            ('high', 'High', 'amber'),
            ('medium', 'Medium', 'blue'),
            ('low', 'Low', 'slate'),
        ],
        'status': [(s, s.replace('_', ' ').title(), 'pine') for s in Issue.VALID_STATUSES],
    }

    created = 0
    for group, items in defaults.items():
        for idx, (key, label, color) in enumerate(items):
            if not SystemConfigOption.query.filter_by(option_group=group, key=key).first():
                db.session.add(SystemConfigOption(
                    option_group=group,
                    key=key,
                    label=label,
                    color=color,
                    sort_order=idx,
                    is_active=True,
                ))
                created += 1
    if created:
        db.session.commit()


def ensure_default_permissions():
    """Seed editable RolePermission rows for all non-admin roles."""
    created = 0
    for role, perms in DEFAULT_PERMISSION_MATRIX.items():
        for perm_key, _desc in PERMISSION_KEYS:
            if not RolePermission.query.filter_by(role=role, permission=perm_key).first():
                db.session.add(RolePermission(
                    role=role,
                    permission=perm_key,
                    allowed=bool(perms.get(perm_key, False)),
                ))
                created += 1
    if created:
        db.session.commit()


def get_options_by_group():
    ensure_default_config_options()
    grouped = {g: [] for g in SystemConfigOption.VALID_GROUPS}
    rows = SystemConfigOption.query.order_by(
        SystemConfigOption.option_group.asc(),
        SystemConfigOption.sort_order.asc(),
        SystemConfigOption.id.asc(),
    ).all()
    for r in rows:
        if r.option_group in grouped:
            grouped[r.option_group].append(r)
    return grouped


def get_permission_matrix():
    ensure_default_permissions()
    roles = ('project_manager', 'developer', 'qa_engineer', 'reporter')
    rows = RolePermission.query.all()
    lookup = {(r.role, r.permission): bool(r.allowed) for r in rows}
    return roles, lookup
