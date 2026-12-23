"""Issue relationships and user subscriptions."""

from extensions import db, utcnow


class IssueLink(db.Model):
    """A directed relationship between two issues."""

    __tablename__ = 'issue_links'

    TYPE_DUPLICATE = 'duplicate'
    TYPE_BLOCKS = 'blocks'
    TYPE_RELATED = 'related'
    VALID_TYPES = [TYPE_DUPLICATE, TYPE_BLOCKS, TYPE_RELATED]

    __table_args__ = (
        db.UniqueConstraint('issue_id', 'linked_issue_id', 'link_type', name='uq_issue_link'),
        db.CheckConstraint('issue_id != linked_issue_id', name='ck_issue_link_not_self'),
        db.CheckConstraint(
            "link_type IN ('duplicate', 'blocks', 'related')",
            name='ck_issue_link_type',
        ),
    )

    id = db.Column(db.Integer, primary_key=True)
    issue_id = db.Column(db.Integer, db.ForeignKey('issues.id'), nullable=False, index=True)
    linked_issue_id = db.Column(db.Integer, db.ForeignKey('issues.id'), nullable=False, index=True)
    link_type = db.Column(db.String(20), nullable=False, default=TYPE_RELATED)
    created_by_id = db.Column(db.Integer, db.ForeignKey('users.id'), nullable=True)
    created_at = db.Column(db.DateTime, default=utcnow, nullable=False)

    issue = db.relationship(
        'Issue',
        foreign_keys=[issue_id],
        backref=db.backref('links', lazy='dynamic', cascade='all, delete-orphan'),
    )
    linked_issue = db.relationship(
        'Issue',
        foreign_keys=[linked_issue_id],
        backref=db.backref('incoming_links', lazy='dynamic', cascade='all, delete-orphan'),
    )
    created_by = db.relationship('User')


class IssueWatcher(db.Model):
    """A user following an issue for status and comment notifications."""

    __tablename__ = 'issue_watchers'
    __table_args__ = (
        db.UniqueConstraint('issue_id', 'user_id', name='uq_issue_watcher'),
    )

    id = db.Column(db.Integer, primary_key=True)
    issue_id = db.Column(db.Integer, db.ForeignKey('issues.id'), nullable=False, index=True)
    user_id = db.Column(db.Integer, db.ForeignKey('users.id'), nullable=False, index=True)
    created_at = db.Column(db.DateTime, default=utcnow, nullable=False)

    issue = db.relationship(
        'Issue',
        backref=db.backref('watchers', lazy='dynamic', cascade='all, delete-orphan'),
    )
    user = db.relationship(
        'User',
        backref=db.backref('issue_watches', lazy='dynamic', cascade='all, delete-orphan'),
    )
