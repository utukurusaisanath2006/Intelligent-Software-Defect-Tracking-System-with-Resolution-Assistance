"""GitHub integration models for repository synchronization."""

from extensions import db, utcnow


class GitHubIntegration(db.Model):
    """GitHub repository connected to an IntelliTrack project."""

    __tablename__ = 'github_integrations'

    id = db.Column(db.Integer, primary_key=True)
    project_id = db.Column(
        db.Integer, db.ForeignKey('projects.id'), nullable=False, index=True
    )
    repository_owner = db.Column(db.String(100), nullable=False)
    repository_name = db.Column(db.String(100), nullable=False)
    repository_full_name = db.Column(db.String(201), nullable=False)
    repository_url = db.Column(db.String(500), nullable=False)

    installation_id = db.Column(db.BigInteger, nullable=True)
    is_active = db.Column(db.Boolean, default=True, nullable=False)
    connected_by = db.Column(
        db.Integer, db.ForeignKey('users.id'), nullable=False
    )

    created_at = db.Column(db.DateTime, default=utcnow, nullable=False)
    updated_at = db.Column(db.DateTime, default=utcnow, onupdate=utcnow)

    __table_args__ = (
        db.UniqueConstraint(
            'project_id', 'repository_full_name',
            name='uq_github_project_repository'
        ),
    )

    project = db.relationship('Project', backref='github_integrations')
    connector = db.relationship('User', foreign_keys=[connected_by])

    def _repr_(self):
        return f'<GitHubIntegration {self.repository_full_name}>'


class GitHubEvent(db.Model):
    """Webhook delivery record used for idempotent event processing."""

    __tablename__ = 'github_events'

    id = db.Column(db.Integer, primary_key=True)
    integration_id = db.Column(
        db.Integer,
        db.ForeignKey('github_integrations.id'),
        nullable=True,
        index=True
    )

    delivery_id = db.Column(db.String(100), unique=True, nullable=False)
    event_type = db.Column(db.String(50), nullable=False)
    action = db.Column(db.String(50), nullable=True)

    processing_status = db.Column(
        db.String(20), default='received', nullable=False
    )
    error_message = db.Column(db.Text, nullable=True)
    received_at = db.Column(db.DateTime, default=utcnow, nullable=False)
    processed_at = db.Column(db.DateTime, nullable=True)

    integration = db.relationship(
        'GitHubIntegration', backref='events'
    )

    def __repr__(self):
        return f'<GitHubEvent {self.delivery_id}: {self.event_type}>'


class GitHubReference(db.Model):
    """Link between an IntelliTrack issue and a GitHub resource."""

    __tablename__ = 'github_references'

    id = db.Column(db.Integer, primary_key=True)
    integration_id = db.Column(
        db.Integer,
        db.ForeignKey('github_integrations.id'),
        nullable=False,
        index=True
    )
    issue_id = db.Column(
        db.Integer, db.ForeignKey('issues.id'), nullable=False, index=True
    )

    reference_type = db.Column(db.String(20), nullable=False)
    external_id = db.Column(db.String(100), nullable=False)
    github_number = db.Column(db.Integer, nullable=True)
    title = db.Column(db.String(300), nullable=True)
    url = db.Column(db.String(500), nullable=False)
    state = db.Column(db.String(30), nullable=True)
    commit_sha = db.Column(db.String(100), nullable=True)
    branch_name = db.Column(db.String(200), nullable=True)

    created_at = db.Column(db.DateTime, default=utcnow, nullable=False)
    updated_at = db.Column(db.DateTime, default=utcnow, onupdate=utcnow)

    __table_args__ = (
        db.UniqueConstraint(
            'integration_id', 'reference_type', 'external_id',
            name='uq_github_reference_external'
        ),
    )

    integration = db.relationship(
        'GitHubIntegration', backref='references'
    )
    issue = db.relationship('Issue', backref='github_references')

    def _repr_(self):
        return f'<GitHubReference {self.reference_type}: {self.external_id}>'