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
    """A hand-over of an issue between two developers, in either direction.

    * ``offer``: the assignee (``from_user``) asks ``to_user`` to take the issue over.
    * ``claim``: a developer (``from_user``) asks the assignee (``to_user``) to hand the
      issue over to them.

    Either way ``to_user`` is the one who accepts or declines.
    """

    __tablename__ = 'transfer_requests'

    STATUS_PENDING = 'pending'
    STATUS_ACCEPTED = 'accepted'
    STATUS_DECLINED = 'declined'
    STATUS_CANCELLED = 'cancelled'
    VALID_STATUSES = [STATUS_PENDING, STATUS_ACCEPTED, STATUS_DECLINED, STATUS_CANCELLED]

    KIND_OFFER = 'offer'
    KIND_CLAIM = 'claim'
    VALID_KINDS = [KIND_OFFER, KIND_CLAIM]

    id = db.Column(db.Integer, primary_key=True)
    issue_id = db.Column(db.Integer, db.ForeignKey('issues.id'), nullable=False, index=True)
    from_user_id = db.Column(db.Integer, db.ForeignKey('users.id'), nullable=False)
    to_user_id = db.Column(db.Integer, db.ForeignKey('users.id'), nullable=False, index=True)
    kind = db.Column(db.String(10), nullable=False, default=KIND_OFFER, server_default=KIND_OFFER)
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

    @property
    def is_claim(self):
        return self.kind == self.KIND_CLAIM

    @property
    def owner_id(self):
        """The developer who holds the issue while the request is pending."""
        return self.to_user_id if self.is_claim else self.from_user_id

    @property
    def new_owner(self):
        """The developer who gets the issue if the request is accepted."""
        return self.from_user if self.is_claim else self.to_user

    def __repr__(self):
        return (f'<TransferRequest issue={self.issue_id} {self.kind} '
                f'{self.from_user_id}->{self.to_user_id} {self.status}>')
