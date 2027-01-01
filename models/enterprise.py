"""Enterprise models: custom permission matrix, approval workflows, and admin system options."""

from extensions import db, utcnow

PERMISSION_KEYS = (
    ('manage_sprints', 'Create & edit sprints'),
    ('manage_releases', 'Create & manage releases'),
    ('approve_issues', 'Approve/reject workflow requests'),
    ('assign_issues', 'Assign & reassign issues'),
    ('archive_issues', 'Archive & restore issues'),
    ('merge_issues', 'Merge duplicate issues'),
    ('manage_labels', 'Create & attach labels'),
    ('export_reports', 'Export CSV/PDF reports'),
    ('view_cicd', 'View CI/CD dashboard'),
)

DEFAULT_PERMISSION_MATRIX = {
    'project_manager': {
        'manage_sprints': True,
        'manage_releases': True,
        'approve_issues': True,
        'assign_issues': True,
        'archive_issues': True,
        'merge_issues': True,
        'manage_labels': True,
        'export_reports': True,
        'view_cicd': True,
    },
    'developer': {
        'manage_sprints': True,
        'manage_releases': True,
        'approve_issues': False,
        'assign_issues': False,
        'archive_issues': False,
        'merge_issues': True,
        'manage_labels': True,
        'export_reports': True,
        'view_cicd': True,
    },
    'qa_engineer': {
        'manage_sprints': False,
        'manage_releases': False,
        'approve_issues': True,
        'assign_issues': False,
        'archive_issues': False,
        'merge_issues': True,
        'manage_labels': True,
        'export_reports': True,
        'view_cicd': True,
    },
    'reporter': {
        'manage_sprints': False,
        'manage_releases': False,
        'approve_issues': False,
        'assign_issues': False,
        'archive_issues': False,
        'merge_issues': False,
        'manage_labels': False,
        'export_reports': False,
        'view_cicd': False,
    },
}


class RolePermission(db.Model):
    """Admin-configurable permission flag for a non-admin role."""

    __tablename__ = 'role_permissions'
    __table_args__ = (
        db.UniqueConstraint('role', 'permission', name='uq_role_permission'),
    )

    id = db.Column(db.Integer, primary_key=True)
    role = db.Column(db.String(30), nullable=False, index=True)
    permission = db.Column(db.String(50), nullable=False)
    allowed = db.Column(db.Boolean, nullable=False, default=False)
    updated_at = db.Column(db.DateTime, default=utcnow, onupdate=utcnow)

    def __repr__(self):
        return f'<RolePermission {self.role}:{self.permission}={self.allowed}>'


class ApprovalRequest(db.Model):
    """Formal multi-step approval gate attached to an issue."""

    __tablename__ = 'approval_requests'

    TYPE_RESOLUTION = 'resolution_approval'
    TYPE_RELEASE = 'release_signoff'
    TYPE_SEVERITY = 'severity_override'
    TYPE_ESCALATION = 'escalation'
    VALID_TYPES = (TYPE_RESOLUTION, TYPE_RELEASE, TYPE_SEVERITY, TYPE_ESCALATION)

    STATUS_PENDING = 'pending'
    STATUS_APPROVED = 'approved'
    STATUS_REJECTED = 'rejected'
    VALID_STATUSES = (STATUS_PENDING, STATUS_APPROVED, STATUS_REJECTED)

    id = db.Column(db.Integer, primary_key=True)
    issue_id = db.Column(db.Integer, db.ForeignKey('issues.id', ondelete='CASCADE'), nullable=False, index=True)
    requested_by = db.Column(db.Integer, db.ForeignKey('users.id'), nullable=False)
    reviewer_id = db.Column(db.Integer, db.ForeignKey('users.id'), nullable=True)
    request_type = db.Column(db.String(30), nullable=False, default=TYPE_RESOLUTION)
    status = db.Column(db.String(20), nullable=False, default=STATUS_PENDING, index=True)
    summary = db.Column(db.String(300), nullable=False, default='')
    decision_note = db.Column(db.Text, nullable=False, default='')
    created_at = db.Column(db.DateTime, default=utcnow, nullable=False)
    decided_at = db.Column(db.DateTime, nullable=True)

    issue = db.relationship('Issue', backref=db.backref('approval_requests', lazy='dynamic', cascade='all, delete-orphan'))
    requester = db.relationship('User', foreign_keys=[requested_by])
    reviewer = db.relationship('User', foreign_keys=[reviewer_id])

    @property
    def type_display(self):
        return self.request_type.replace('_', ' ').title()

    def to_dict(self):
        return {
            'id': self.id,
            'issue_id': self.issue_id,
            'request_type': self.request_type,
            'status': self.status,
            'summary': self.summary,
            'decision_note': self.decision_note,
            'requested_by': self.requester.full_name if self.requester else None,
            'reviewer': self.reviewer.full_name if self.reviewer else None,
            'created_at': self.created_at.isoformat() if self.created_at else None,
            'decided_at': self.decided_at.isoformat() if self.decided_at else None,
        }

    def __repr__(self):
        return f'<ApprovalRequest {self.id} {self.request_type} ({self.status})>'


class SystemConfigOption(db.Model):
    """Admin-editable metadata for categories, severities, priorities, and workflow states."""

    __tablename__ = 'system_config_options'
    __table_args__ = (
        db.UniqueConstraint('option_group', 'key', name='uq_config_group_key'),
    )

    VALID_GROUPS = ('category', 'severity', 'priority', 'status')

    id = db.Column(db.Integer, primary_key=True)
    option_group = db.Column(db.String(30), nullable=False, index=True)
    key = db.Column(db.String(40), nullable=False)
    label = db.Column(db.String(80), nullable=False)
    color = db.Column(db.String(20), nullable=False, default='pine')
    sort_order = db.Column(db.Integer, nullable=False, default=0)
    is_active = db.Column(db.Boolean, nullable=False, default=True, server_default=db.true())
    updated_at = db.Column(db.DateTime, default=utcnow, onupdate=utcnow)

    def to_dict(self):
        return {
            'id': self.id,
            'option_group': self.option_group,
            'key': self.key,
            'label': self.label,
            'color': self.color,
            'sort_order': self.sort_order,
            'is_active': bool(self.is_active),
        }

    def __repr__(self):
        return f'<SystemConfigOption {self.option_group}:{self.key}>'
