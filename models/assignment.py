"""Assignment control: admin locks and developer-to-developer transfer requests.

Both live in their own tables so the existing ``issues`` table is untouched.
"""

from datetime import datetime
from extensions import db


class AssignmentLock(db.Model):
    """An admin-forced assignment. While it exists the assignee cannot hand the issue on."""

    __tablename__ = 'assignment_locks'

    id = db.Column(db.Integer, primary_key=True)
    issue_id = db.Column(db.Integer, db.ForeignKey('issues.id'), nullable=False, unique=True, index=True)
    locked_by_id = db.Column(db.Integer, db.ForeignKey('users.id'), nullable=False)
    reason = db.Column(db.Text, nullable=False, default='')
    created_at = db.Column(db.DateTime, default=datetime.utcnow, nullable=False)

    issue = db.relationship('Issue', backref=db.backref('assignment_lock', uselist=False))
    locked_by = db.relationship('User')

    def __repr__(self):
        return f'<AssignmentLock issue={self.issue_id}>'


class TransferRequest(db.Model):
    """A developer asking another developer to take over an issue."""

    __tablename__ = 'transfer_requests'

    STATUS_PENDING = 'pending'
    STATUS_ACCEPTED = 'accepted'
    STATUS_DECLINED = 'declined'
    STATUS_CANCELLED = 'cancelled'
    VALID_STATUSES = [STATUS_PENDING, STATUS_ACCEPTED, STATUS_DECLINED, STATUS_CANCELLED]

    id = db.Column(db.Integer, primary_key=True)
    issue_id = db.Column(db.Integer, db.ForeignKey('issues.id'), nullable=False, index=True)
    from_user_id = db.Column(db.Integer, db.ForeignKey('users.id'), nullable=False)
    to_user_id = db.Column(db.Integer, db.ForeignKey('users.id'), nullable=False, index=True)
    reason = db.Column(db.Text, nullable=False, default='')
    status = db.Column(db.String(20), nullable=False, default=STATUS_PENDING, index=True)
    response_note = db.Column(db.Text, nullable=False, default='')
    created_at = db.Column(db.DateTime, default=datetime.utcnow, nullable=False)
    decided_at = db.Column(db.DateTime, nullable=True)

    issue = db.relationship('Issue', backref=db.backref('transfer_requests', lazy='dynamic'))
    from_user = db.relationship('User', foreign_keys=[from_user_id])
    to_user = db.relationship('User', foreign_keys=[to_user_id])

    @property
    def is_pending(self):
        return self.status == self.STATUS_PENDING

    def __repr__(self):
        return f'<TransferRequest issue={self.issue_id} {self.from_user_id}->{self.to_user_id} {self.status}>'
