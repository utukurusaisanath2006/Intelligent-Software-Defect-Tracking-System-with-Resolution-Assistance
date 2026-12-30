"""Supporting models: labels, saved filters, recently viewed issues, and outgoing webhooks."""

import re
from extensions import db, utcnow

# Association table for Issue <-> Label many-to-many relationship
issue_labels = db.Table(
    'issue_labels',
    db.Column('issue_id', db.Integer, db.ForeignKey('issues.id', ondelete='CASCADE'), primary_key=True),
    db.Column('label_id', db.Integer, db.ForeignKey('labels.id', ondelete='CASCADE'), primary_key=True),
)

LABEL_COLOR_KEYS = ('pine', 'blue', 'red', 'amber', 'teal', 'slate')


class Label(db.Model):
    """Reusable tag/label attached to issues (scoped per project or global when project_id is NULL)."""

    __tablename__ = 'labels'
    __table_args__ = (
        db.UniqueConstraint('name', 'project_id', name='uq_label_name_project'),
    )

    id = db.Column(db.Integer, primary_key=True)
    name = db.Column(db.String(40), nullable=False)
    color = db.Column(db.String(20), nullable=False, default='pine')
    project_id = db.Column(db.Integer, db.ForeignKey('projects.id'), nullable=True, index=True)
    created_at = db.Column(db.DateTime, default=utcnow, nullable=False)

    project = db.relationship('Project', backref='labels')

    @property
    def css_color(self):
        return self.color if self.color in LABEL_COLOR_KEYS else 'pine'

    @staticmethod
    def normalize_name(raw_name):
        cleaned = re.sub(r'\s+', '-', (raw_name or '').strip().lower())
        return re.sub(r'[^a-z0-9._-]', '', cleaned)[:40]

    def to_dict(self):
        return {
            'id': self.id,
            'name': self.name,
            'color': self.css_color,
            'project_id': self.project_id,
        }

    def __repr__(self):
        return f'<Label {self.name}>'


class SavedFilter(db.Model):
    """User-saved issue list filter preset."""

    __tablename__ = 'saved_filters'

    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey('users.id', ondelete='CASCADE'), nullable=False, index=True)
    name = db.Column(db.String(80), nullable=False)
    query_string = db.Column(db.String(500), nullable=False, default='')
    created_at = db.Column(db.DateTime, default=utcnow, nullable=False)

    user = db.relationship('User', backref='saved_filters')

    def to_dict(self):
        return {
            'id': self.id,
            'name': self.name,
            'query_string': self.query_string,
            'created_at': self.created_at.isoformat() if self.created_at else None,
        }

    def __repr__(self):
        return f'<SavedFilter {self.name}>'


class RecentlyViewedIssue(db.Model):
    """Tracks the latest issues viewed by each user."""

    __tablename__ = 'recently_viewed_issues'
    __table_args__ = (
        db.UniqueConstraint('user_id', 'issue_id', name='uq_recently_viewed_user_issue'),
    )

    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey('users.id', ondelete='CASCADE'), nullable=False, index=True)
    issue_id = db.Column(db.Integer, db.ForeignKey('issues.id', ondelete='CASCADE'), nullable=False, index=True)
    viewed_at = db.Column(db.DateTime, default=utcnow, nullable=False, index=True)

    user = db.relationship('User', backref='recently_viewed')
    issue = db.relationship('Issue')

    def __repr__(self):
        return f'<RecentlyViewed u={self.user_id} i={self.issue_id}>'


class OutgoingWebhook(db.Model):
    """Configurable outgoing HTTP webhook subscribed to IntelliTrack lifecycle events."""

    __tablename__ = 'outgoing_webhooks'

    SUPPORTED_EVENTS = (
        'issue.created',
        'issue.assigned',
        'issue.status_changed',
        'comment.created',
        'release.updated',
        'build.received',
    )

    id = db.Column(db.Integer, primary_key=True)
    name = db.Column(db.String(100), nullable=False)
    target_url = db.Column(db.String(500), nullable=False)
    secret = db.Column(db.String(128), nullable=False, default='')
    events = db.Column(db.String(300), nullable=False, default='issue.created,issue.status_changed')
    is_active = db.Column(db.Boolean, nullable=False, default=True, server_default=db.true())
    created_by = db.Column(db.Integer, db.ForeignKey('users.id'), nullable=True)
    created_at = db.Column(db.DateTime, default=utcnow, nullable=False)
    updated_at = db.Column(db.DateTime, default=utcnow, onupdate=utcnow)

    creator = db.relationship('User', foreign_keys=[created_by])
    deliveries = db.relationship(
        'WebhookDelivery',
        backref='webhook',
        lazy='dynamic',
        cascade='all, delete-orphan',
        order_by='WebhookDelivery.delivered_at.desc()',
    )

    @property
    def event_list(self):
        return [e.strip() for e in (self.events or '').split(',') if e.strip()]

    def subscribes_to(self, event_name):
        evts = self.event_list
        return '*' in evts or event_name in evts

    def to_dict(self):
        return {
            'id': self.id,
            'name': self.name,
            'target_url': self.target_url,
            'events': self.event_list,
            'has_secret': bool(self.secret),
            'is_active': bool(self.is_active),
            'created_at': self.created_at.isoformat() if self.created_at else None,
        }

    def __repr__(self):
        return f'<OutgoingWebhook {self.name}>'


class WebhookDelivery(db.Model):
    """Audit record for an outgoing webhook delivery attempt."""

    __tablename__ = 'webhook_deliveries'

    id = db.Column(db.Integer, primary_key=True)
    webhook_id = db.Column(
        db.Integer,
        db.ForeignKey('outgoing_webhooks.id', ondelete='CASCADE'),
        nullable=False,
        index=True,
    )
    event_type = db.Column(db.String(50), nullable=False)
    status_code = db.Column(db.Integer, nullable=True)
    success = db.Column(db.Boolean, nullable=False, default=False)
    response_excerpt = db.Column(db.String(300), nullable=False, default='')
    error_message = db.Column(db.String(300), nullable=False, default='')
    duration_ms = db.Column(db.Integer, nullable=False, default=0)
    delivered_at = db.Column(db.DateTime, default=utcnow, nullable=False, index=True)

    def __repr__(self):
        return f'<WebhookDelivery {self.id} wh={self.webhook_id} ok={self.success}>'
