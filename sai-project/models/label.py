"""Project-scoped labels for grouping issues."""

from extensions import db, utcnow


issue_labels = db.Table(
    'issue_labels',
    db.Column('issue_id', db.Integer, db.ForeignKey('issues.id'), primary_key=True),
    db.Column('label_id', db.Integer, db.ForeignKey('labels.id'), primary_key=True),
)


class Label(db.Model):
    """A coloured tag shared by issues in one project."""

    __tablename__ = 'labels'
    __table_args__ = (
        db.UniqueConstraint('project_id', 'name', name='uq_label_project_name'),
    )

    id = db.Column(db.Integer, primary_key=True)
    project_id = db.Column(db.Integer, db.ForeignKey('projects.id'), nullable=False, index=True)
    name = db.Column(db.String(50), nullable=False)
    color = db.Column(db.String(7), nullable=False, default='#6B7280')
    created_at = db.Column(db.DateTime, default=utcnow, nullable=False)

    issues = db.relationship('Issue', secondary=issue_labels, back_populates='labels')

    def __repr__(self):
        return f'<Label {self.name}>'
