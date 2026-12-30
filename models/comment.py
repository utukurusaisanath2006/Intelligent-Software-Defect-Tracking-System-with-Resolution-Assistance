"""Comment model for issue discussions with threading, editing, and soft delete."""

from extensions import db, utcnow


class Comment(db.Model):
    """User comment on an issue (supports replies, edits, and soft deletion)."""

    __tablename__ = 'comments'

    id = db.Column(db.Integer, primary_key=True)
    issue_id = db.Column(db.Integer, db.ForeignKey('issues.id'), nullable=False, index=True)
    author_id = db.Column(db.Integer, db.ForeignKey('users.id'), nullable=False)
    parent_id = db.Column(db.Integer, db.ForeignKey('comments.id'), nullable=True, index=True)
    body = db.Column(db.Text, nullable=False)
    edited_at = db.Column(db.DateTime, nullable=True)
    is_deleted = db.Column(db.Boolean, nullable=False, default=False, server_default=db.false())
    created_at = db.Column(db.DateTime, default=utcnow, nullable=False)
    updated_at = db.Column(db.DateTime, default=utcnow, onupdate=utcnow)

    replies = db.relationship(
        'Comment',
        backref=db.backref('parent', remote_side=[id]),
        lazy='dynamic',
        order_by='Comment.created_at.asc()',
    )

    @property
    def display_body(self):
        return '[Comment deleted]' if self.is_deleted else self.body

    def to_dict(self):
        return {
            'id': self.id,
            'issue_id': self.issue_id,
            'author_id': self.author_id,
            'parent_id': self.parent_id,
            'author_name': self.author.full_name if self.author else None,
            'author_initials': self.author.initials if self.author else '??',
            'body': self.display_body,
            'is_deleted': bool(self.is_deleted),
            'edited_at': self.edited_at.isoformat() if self.edited_at else None,
            'created_at': self.created_at.isoformat() if self.created_at else None,
        }

    def __repr__(self):
        return f'<Comment {self.id} on issue {self.issue_id}>'
