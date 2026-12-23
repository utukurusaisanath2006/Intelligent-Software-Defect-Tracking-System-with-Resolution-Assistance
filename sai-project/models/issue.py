"""Issue model — the core of IntelliTrack."""

from datetime import datetime, timezone
from sqlalchemy import event
from sqlalchemy.orm import Session, with_loader_criteria
from extensions import db, utcnow


class Issue(db.Model):
    """Software defect or feature request."""

    __tablename__ = 'issues'
    __table_args__ = (
        db.Index('ix_issues_project_status_priority', 'project_id', 'status', 'priority'),
        db.Index('ix_issues_assignee_status', 'assignee_id', 'status'),
    )

    # Issue types
    TYPE_BUG = 'bug'
    TYPE_FEATURE = 'feature'
    TYPE_ENHANCEMENT = 'enhancement'
    TYPE_TECHNICAL_DEBT = 'technical_debt'
    VALID_TYPES = [TYPE_BUG, TYPE_FEATURE, TYPE_ENHANCEMENT, TYPE_TECHNICAL_DEBT]

    # Severities
    SEV_CRITICAL = 'critical'
    SEV_MAJOR = 'major'
    SEV_MINOR = 'minor'
    SEV_TRIVIAL = 'trivial'
    VALID_SEVERITIES = [SEV_CRITICAL, SEV_MAJOR, SEV_MINOR, SEV_TRIVIAL]

    # Priorities
    PRI_URGENT = 'urgent'
    PRI_HIGH = 'high'
    PRI_MEDIUM = 'medium'
    PRI_LOW = 'low'
    VALID_PRIORITIES = [PRI_URGENT, PRI_HIGH, PRI_MEDIUM, PRI_LOW]

    # Statuses (workflow states)
    STATUS_REPORTED = 'reported'
    STATUS_TRIAGING = 'triaging'
    STATUS_ASSIGNED = 'assigned'
    STATUS_IN_PROGRESS = 'in_progress'
    STATUS_CODE_REVIEW = 'code_review'
    STATUS_QA_VERIFICATION = 'qa_verification'
    STATUS_RESOLVED = 'resolved'
    STATUS_CLOSED = 'closed'
    STATUS_REOPENED = 'reopened'
    VALID_STATUSES = [
        STATUS_REPORTED, STATUS_TRIAGING, STATUS_ASSIGNED, STATUS_IN_PROGRESS,
        STATUS_CODE_REVIEW, STATUS_QA_VERIFICATION, STATUS_RESOLVED,
        STATUS_CLOSED, STATUS_REOPENED,
    ]
    OPEN_STATUSES = [
        STATUS_REPORTED, STATUS_TRIAGING, STATUS_ASSIGNED, STATUS_IN_PROGRESS,
        STATUS_CODE_REVIEW, STATUS_QA_VERIFICATION, STATUS_REOPENED,
    ]

    # Categories
    VALID_CATEGORIES = [
        'ui_ux', 'backend_api', 'database', 'authentication',
        'performance', 'security', 'integration', 'configuration', 'other',
    ]

    id = db.Column(db.Integer, primary_key=True)
    issue_key = db.Column(db.String(20), unique=True, nullable=False, index=True)
    title = db.Column(db.String(200), nullable=False)
    description = db.Column(db.Text, default='')
    issue_type = db.Column(db.String(20), nullable=False, default=TYPE_BUG)
    category = db.Column(db.String(30), default='other')
    severity = db.Column(db.String(20), nullable=False, default=SEV_MINOR)
    predicted_severity = db.Column(db.String(20), nullable=True)
    priority = db.Column(db.String(20), nullable=False, default=PRI_MEDIUM)
    status = db.Column(db.String(30), nullable=False, default=STATUS_REPORTED, index=True)
    component = db.Column(db.String(100), default='')
    environment = db.Column(db.String(200), default='')
    steps_to_reproduce = db.Column(db.Text, default='')
    expected_result = db.Column(db.Text, default='')
    actual_result = db.Column(db.Text, default='')
    root_cause = db.Column(db.Text, default='')
    resolution_notes = db.Column(db.Text, default='')

    # Foreign keys
    project_id = db.Column(db.Integer, db.ForeignKey('projects.id'), nullable=False, index=True)
    reporter_id = db.Column(db.Integer, db.ForeignKey('users.id'), nullable=False)
    assignee_id = db.Column(db.Integer, db.ForeignKey('users.id'), nullable=True, index=True)
    sprint_id = db.Column(db.Integer, db.ForeignKey('sprints.id'), nullable=True)
    release_id = db.Column(db.Integer, db.ForeignKey('releases.id'), nullable=True)

    # Timestamps
    created_at = db.Column(db.DateTime, default=utcnow, nullable=False, index=True)
    updated_at = db.Column(db.DateTime, default=utcnow, onupdate=utcnow)
    resolved_at = db.Column(db.DateTime, nullable=True)
    deleted_at = db.Column(db.DateTime, nullable=True, index=True)

    # Relationships
    labels = db.relationship('Label', secondary='issue_labels', back_populates='issues')
    comments = db.relationship('Comment', backref='issue', lazy='dynamic',
                               cascade='all, delete-orphan', order_by='Comment.created_at')
    activities = db.relationship('Activity', backref='issue', lazy='dynamic',
                                 cascade='all, delete-orphan', order_by='Activity.created_at.desc()')
    attachments = db.relationship('Attachment', backref='issue', lazy='dynamic',
                                  cascade='all, delete-orphan')

    @property
    def is_deleted(self):
        return self.deleted_at is not None

    def soft_delete(self):
        self.deleted_at = utcnow()

    def restore(self):
        self.deleted_at = None

    @classmethod
    def active_query(cls):
        return cls.query.filter(cls.deleted_at.is_(None))

    @property
    def is_open(self):
        return self.status in self.OPEN_STATUSES

    @property
    def status_display(self):
        return self.status.replace('_', ' ').title()

    @property
    def type_display(self):
        return self.issue_type.replace('_', ' ').title()

    @property
    def severity_display(self):
        return self.severity.title()

    @property
    def priority_display(self):
        return self.priority.title()

    @property
    def category_display(self):
        return self.category.replace('_', '/').upper() if self.category else 'Other'

    SLA_HOURS = {
        SEV_CRITICAL: 24,
        SEV_MAJOR: 72,
        SEV_MINOR: 168,
        SEV_TRIVIAL: 336,
    }

    @property
    def sla_status(self):
        """Return SLA aging status for open issues."""
        target = self.SLA_HOURS.get(self.severity, 168)
        if not self.created_at or self.status in (self.STATUS_RESOLVED, self.STATUS_CLOSED):
            return {'state': 'met', 'label': 'SLA Met', 'target_hours': target, 'elapsed_hours': 0}
        elapsed = (datetime.now(timezone.utc).replace(tzinfo=None) - self.created_at).total_seconds() / 3600.0
        if elapsed >= target:
            overdue = max(1, int(elapsed - target))
            return {'state': 'breached', 'label': f'SLA Breached (+{overdue}h)', 'target_hours': target, 'elapsed_hours': round(elapsed, 1)}
        if elapsed >= target * 0.75:
            remaining = max(1, int(target - elapsed))
            return {'state': 'due_soon', 'label': f'SLA Due ({remaining}h left)', 'target_hours': target, 'elapsed_hours': round(elapsed, 1)}
        remaining = max(1, int(target - elapsed))
        return {'state': 'on_track', 'label': f'{remaining}h left', 'target_hours': target, 'elapsed_hours': round(elapsed, 1)}

    def to_dict(self):
        """Serialize issue to dictionary."""
        return {
            'id': self.id,
            'issue_key': self.issue_key,
            'title': self.title,
            'description': self.description,
            'issue_type': self.issue_type,
            'category': self.category,
            'severity': self.severity,
            'priority': self.priority,
            'status': self.status,
            'component': self.component,
            'environment': self.environment,
            'project_id': self.project_id,
            'project_name': self.project.name if self.project else None,
            'project_key': self.project.key if self.project else None,
            'reporter_id': self.reporter_id,
            'reporter_name': self.reporter.full_name if self.reporter else None,
            'assignee_id': self.assignee_id,
            'assignee_name': self.assignee.full_name if self.assignee else None,
            'created_at': self.created_at.isoformat() if self.created_at else None,
            'updated_at': self.updated_at.isoformat() if self.updated_at else None,
            'resolved_at': self.resolved_at.isoformat() if self.resolved_at else None,
        }

    def __repr__(self):
        return f'<Issue {self.issue_key}: {self.title[:40]}>'


@event.listens_for(Session, 'do_orm_execute')
def _exclude_soft_deleted_issues(execute_state):
    if (
        execute_state.is_select
        and not execute_state.execution_options.get('include_deleted', False)
    ):
        execute_state.statement = execute_state.statement.options(
            with_loader_criteria(
                Issue,
                lambda issue: issue.deleted_at.is_(None),
                include_aliases=True,
            )
        )
