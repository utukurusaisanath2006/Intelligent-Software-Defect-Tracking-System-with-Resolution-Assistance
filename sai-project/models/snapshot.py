"""Daily sprint snapshots for burndown charts."""

from extensions import db, utcnow


class SprintSnapshot(db.Model):
    """Issue totals for one sprint on one calendar day."""

    __tablename__ = 'sprint_snapshots'
    __table_args__ = (
        db.UniqueConstraint('sprint_id', 'snapshot_date', name='uq_sprint_snapshot_day'),
    )

    id = db.Column(db.Integer, primary_key=True)
    sprint_id = db.Column(db.Integer, db.ForeignKey('sprints.id'), nullable=False, index=True)
    snapshot_date = db.Column(db.Date, nullable=False)
    total_issues = db.Column(db.Integer, nullable=False, default=0)
    open_issues = db.Column(db.Integer, nullable=False, default=0)
    done_issues = db.Column(db.Integer, nullable=False, default=0)
    created_at = db.Column(db.DateTime, default=utcnow, nullable=False)

    sprint = db.relationship(
        'Sprint',
        backref=db.backref('snapshots', lazy='dynamic', cascade='all, delete-orphan'),
    )
