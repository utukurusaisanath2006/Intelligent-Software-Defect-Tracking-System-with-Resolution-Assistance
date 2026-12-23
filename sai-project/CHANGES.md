# Code added in this update

Changes to EXISTING files are first, then the NEW files in full.

## 1. models/issue.py (changed - 3 small additions)

```python
# a) new column (after resolved_at)
deleted_at = db.Column(db.DateTime, nullable=True, index=True)

# b) new relationship (under "# Relationships")
labels = db.relationship('Label', secondary='issue_labels', back_populates='issues')

# c) new helper methods (before the first @property)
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
```

## 2. models/__init__.py (changed)

```python
from models.label import Label, issue_labels
from models.issue_link import IssueLink, IssueWatcher
from models.snapshot import SprintSnapshot
# ...and these names added to __all__
```

## 3. models/label.py (new)

```python
"""Labels (tags) for grouping issues. Many-to-many with issues."""

from extensions import db, utcnow

# Association table: one row per (issue, label) pair
issue_labels = db.Table(
    'issue_labels',
    db.Column('issue_id', db.Integer, db.ForeignKey('issues.id'), primary_key=True),
    db.Column('label_id', db.Integer, db.ForeignKey('labels.id'), primary_key=True),
)


class Label(db.Model):
    """A coloured tag that belongs to one project, e.g. 'login' or 'urgent'."""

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
```

## 4. models/issue_link.py (new)

```python
"""Links between issues (duplicate / blocks / related) and issue watchers."""

from extensions import db, utcnow


class IssueLink(db.Model):
    """A link from one issue to another, e.g. 'ISSUE-5 blocks ISSUE-9'."""

    __tablename__ = 'issue_links'

    TYPE_DUPLICATE = 'duplicate'
    TYPE_BLOCKS = 'blocks'
    TYPE_RELATED = 'related'
    VALID_TYPES = [TYPE_DUPLICATE, TYPE_BLOCKS, TYPE_RELATED]

    __table_args__ = (
        db.UniqueConstraint('issue_id', 'linked_issue_id', 'link_type', name='uq_issue_link'),
        db.CheckConstraint('issue_id != linked_issue_id', name='ck_issue_link_not_self'),
        db.CheckConstraint("link_type IN ('duplicate', 'blocks', 'related')", name='ck_issue_link_type'),
    )

    id = db.Column(db.Integer, primary_key=True)
    issue_id = db.Column(db.Integer, db.ForeignKey('issues.id'), nullable=False, index=True)
    linked_issue_id = db.Column(db.Integer, db.ForeignKey('issues.id'), nullable=False, index=True)
    link_type = db.Column(db.String(20), nullable=False, default=TYPE_RELATED)
    created_by_id = db.Column(db.Integer, db.ForeignKey('users.id'), nullable=True)
    created_at = db.Column(db.DateTime, default=utcnow, nullable=False)

    issue = db.relationship(
        'Issue', foreign_keys=[issue_id],
        backref=db.backref('links', lazy='dynamic', cascade='all, delete-orphan'))
    linked_issue = db.relationship(
        'Issue', foreign_keys=[linked_issue_id],
        backref=db.backref('incoming_links', lazy='dynamic', cascade='all, delete-orphan'))

    def __repr__(self):
        return f'<IssueLink {self.issue_id} {self.link_type} {self.linked_issue_id}>'


class IssueWatcher(db.Model):
    """A user who follows an issue and wants to be notified about it."""

    __tablename__ = 'issue_watchers'
    __table_args__ = (
        db.UniqueConstraint('issue_id', 'user_id', name='uq_issue_watcher'),
    )

    id = db.Column(db.Integer, primary_key=True)
    issue_id = db.Column(db.Integer, db.ForeignKey('issues.id'), nullable=False, index=True)
    user_id = db.Column(db.Integer, db.ForeignKey('users.id'), nullable=False, index=True)
    created_at = db.Column(db.DateTime, default=utcnow, nullable=False)

    issue = db.relationship(
        'Issue', backref=db.backref('watchers', lazy='dynamic', cascade='all, delete-orphan'))
    user = db.relationship('User')

    def __repr__(self):
        return f'<IssueWatcher issue={self.issue_id} user={self.user_id}>'
```

## 5. models/snapshot.py (new)

```python
"""Daily sprint snapshots, used to draw a real burndown chart."""

from extensions import db, utcnow


class SprintSnapshot(db.Model):
    """Issue counts of one sprint on one day."""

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
        'Sprint', backref=db.backref('snapshots', lazy='dynamic', cascade='all, delete-orphan'))

    def __repr__(self):
        return f'<SprintSnapshot sprint={self.sprint_id} {self.snapshot_date}>'
```

## 6. migrations/versions/d5e6f7a8b9c0_labels_links_watchers_snapshots_softdelete.py (new)

```python
"""Add labels, issue links, watchers, sprint snapshots and soft delete

Revision ID: d5e6f7a8b9c0
Revises: 4a8b2c9d1e03
Create Date: 2026-12-10 12:00:00.000000

"""
from alembic import op
import sqlalchemy as sa


revision = 'd5e6f7a8b9c0'
down_revision = '4a8b2c9d1e03'
branch_labels = None
depends_on = None


def upgrade():
    # 1. Labels (tags) and the issue <-> label link table
    op.create_table(
        'labels',
        sa.Column('id', sa.Integer(), nullable=False),
        sa.Column('project_id', sa.Integer(), nullable=False),
        sa.Column('name', sa.String(length=50), nullable=False),
        sa.Column('color', sa.String(length=7), nullable=False),
        sa.Column('created_at', sa.DateTime(), nullable=False),
        sa.ForeignKeyConstraint(['project_id'], ['projects.id']),
        sa.PrimaryKeyConstraint('id'),
        sa.UniqueConstraint('project_id', 'name', name='uq_label_project_name'),
    )
    op.create_index('ix_labels_project_id', 'labels', ['project_id'])
    op.create_table(
        'issue_labels',
        sa.Column('issue_id', sa.Integer(), nullable=False),
        sa.Column('label_id', sa.Integer(), nullable=False),
        sa.ForeignKeyConstraint(['issue_id'], ['issues.id']),
        sa.ForeignKeyConstraint(['label_id'], ['labels.id']),
        sa.PrimaryKeyConstraint('issue_id', 'label_id'),
    )

    # 2. Links between issues (duplicate / blocks / related)
    op.create_table(
        'issue_links',
        sa.Column('id', sa.Integer(), nullable=False),
        sa.Column('issue_id', sa.Integer(), nullable=False),
        sa.Column('linked_issue_id', sa.Integer(), nullable=False),
        sa.Column('link_type', sa.String(length=20), nullable=False),
        sa.Column('created_by_id', sa.Integer(), nullable=True),
        sa.Column('created_at', sa.DateTime(), nullable=False),
        sa.CheckConstraint('issue_id != linked_issue_id', name='ck_issue_link_not_self'),
        sa.CheckConstraint("link_type IN ('duplicate', 'blocks', 'related')", name='ck_issue_link_type'),
        sa.ForeignKeyConstraint(['issue_id'], ['issues.id']),
        sa.ForeignKeyConstraint(['linked_issue_id'], ['issues.id']),
        sa.ForeignKeyConstraint(['created_by_id'], ['users.id']),
        sa.PrimaryKeyConstraint('id'),
        sa.UniqueConstraint('issue_id', 'linked_issue_id', 'link_type', name='uq_issue_link'),
    )
    op.create_index('ix_issue_links_issue_id', 'issue_links', ['issue_id'])
    op.create_index('ix_issue_links_linked_issue_id', 'issue_links', ['linked_issue_id'])

    # 3. Watchers (users who follow an issue)
    op.create_table(
        'issue_watchers',
        sa.Column('id', sa.Integer(), nullable=False),
        sa.Column('issue_id', sa.Integer(), nullable=False),
        sa.Column('user_id', sa.Integer(), nullable=False),
        sa.Column('created_at', sa.DateTime(), nullable=False),
        sa.ForeignKeyConstraint(['issue_id'], ['issues.id']),
        sa.ForeignKeyConstraint(['user_id'], ['users.id']),
        sa.PrimaryKeyConstraint('id'),
        sa.UniqueConstraint('issue_id', 'user_id', name='uq_issue_watcher'),
    )
    op.create_index('ix_issue_watchers_issue_id', 'issue_watchers', ['issue_id'])
    op.create_index('ix_issue_watchers_user_id', 'issue_watchers', ['user_id'])

    # 4. Daily sprint snapshots (for burndown chart)
    op.create_table(
        'sprint_snapshots',
        sa.Column('id', sa.Integer(), nullable=False),
        sa.Column('sprint_id', sa.Integer(), nullable=False),
        sa.Column('snapshot_date', sa.Date(), nullable=False),
        sa.Column('total_issues', sa.Integer(), nullable=False),
        sa.Column('open_issues', sa.Integer(), nullable=False),
        sa.Column('done_issues', sa.Integer(), nullable=False),
        sa.Column('created_at', sa.DateTime(), nullable=False),
        sa.ForeignKeyConstraint(['sprint_id'], ['sprints.id']),
        sa.PrimaryKeyConstraint('id'),
        sa.UniqueConstraint('sprint_id', 'snapshot_date', name='uq_sprint_snapshot_day'),
    )
    op.create_index('ix_sprint_snapshots_sprint_id', 'sprint_snapshots', ['sprint_id'])

    # 5. Soft delete column on issues
    with op.batch_alter_table('issues') as batch_op:
        batch_op.add_column(sa.Column('deleted_at', sa.DateTime(), nullable=True))
        batch_op.create_index('ix_issues_deleted_at', ['deleted_at'], unique=False)


def downgrade():
    with op.batch_alter_table('issues') as batch_op:
        batch_op.drop_index('ix_issues_deleted_at')
        batch_op.drop_column('deleted_at')

    op.drop_index('ix_sprint_snapshots_sprint_id', table_name='sprint_snapshots')
    op.drop_table('sprint_snapshots')

    op.drop_index('ix_issue_watchers_user_id', table_name='issue_watchers')
    op.drop_index('ix_issue_watchers_issue_id', table_name='issue_watchers')
    op.drop_table('issue_watchers')

    op.drop_index('ix_issue_links_linked_issue_id', table_name='issue_links')
    op.drop_index('ix_issue_links_issue_id', table_name='issue_links')
    op.drop_table('issue_links')

    op.drop_table('issue_labels')
    op.drop_index('ix_labels_project_id', table_name='labels')
    op.drop_table('labels')
```

## 7. services/sprint_snapshot_service.py (new)

```python
"""Sprint snapshots: save daily counts and build burndown data."""

from datetime import date as date_cls
from extensions import db
from models.issue import Issue
from models.snapshot import SprintSnapshot

DONE_STATUSES = [Issue.STATUS_RESOLVED, Issue.STATUS_CLOSED]


class SprintSnapshotService:
    """Helpers for the sprint_snapshots table."""

    @staticmethod
    def take_snapshot(sprint, day=None):
        """Save (or update) today's counts for a sprint. Trashed issues are ignored."""
        day = day or date_cls.today()
        issues = Issue.query.filter(
            Issue.sprint_id == sprint.id, Issue.deleted_at.is_(None))
        total = issues.count()
        done = issues.filter(Issue.status.in_(DONE_STATUSES)).count()

        snap = SprintSnapshot.query.filter_by(
            sprint_id=sprint.id, snapshot_date=day).first()
        if snap is None:
            snap = SprintSnapshot(sprint_id=sprint.id, snapshot_date=day)
            db.session.add(snap)
        snap.total_issues = total
        snap.done_issues = done
        snap.open_issues = total - done
        db.session.commit()
        return snap

    @staticmethod
    def get_burndown(sprint):
        """Return one row per saved day, with an 'ideal' line if the sprint has dates."""
        snaps = (SprintSnapshot.query.filter_by(sprint_id=sprint.id)
                 .order_by(SprintSnapshot.snapshot_date).all())
        if not snaps:
            return []

        first_open = snaps[0].open_issues
        can_draw_ideal = (
            sprint.start_date and sprint.end_date and sprint.end_date > sprint.start_date)
        span = (sprint.end_date - sprint.start_date).days if can_draw_ideal else None

        rows = []
        for s in snaps:
            row = {
                'date': s.snapshot_date.isoformat(),
                'total': s.total_issues,
                'open': s.open_issues,
                'done': s.done_issues,
                'ideal': None,
            }
            if can_draw_ideal:
                passed = (s.snapshot_date - sprint.start_date).days
                row['ideal'] = round(max(0, first_open * (1 - passed / span)), 1)
            rows.append(row)
        return rows
```

## 8. backup_db.py (new)

```python
"""Backup and restore the SQLite database.

Usage:
    python backup_db.py                   # make a backup in backups/
    python backup_db.py restore <file>    # restore from a backup file
"""

import os
import shutil
import sqlite3
import sys
from datetime import datetime

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
DB_PATH = os.path.join(BASE_DIR, 'instance', 'intellitrack.db')
BACKUP_DIR = os.path.join(BASE_DIR, 'backups')


def backup(db_path=DB_PATH, backup_dir=BACKUP_DIR):
    """Copy the database safely (works even while the app is running)."""
    os.makedirs(backup_dir, exist_ok=True)
    stamp = datetime.now().strftime('%Y%m%d_%H%M%S')
    target = os.path.join(backup_dir, f'intellitrack_{stamp}.db')
    src = sqlite3.connect(db_path)
    dst = sqlite3.connect(target)
    with dst:
        src.backup(dst)
    src.close()
    dst.close()
    return target


def restore(backup_file, db_path=DB_PATH):
    """Replace the database with a backup. The old file is kept as .before_restore."""
    if not os.path.exists(backup_file):
        raise FileNotFoundError(backup_file)
    if os.path.exists(db_path):
        shutil.copy2(db_path, db_path + '.before_restore')
    shutil.copy2(backup_file, db_path)
    return db_path


if __name__ == '__main__':
    if len(sys.argv) >= 3 and sys.argv[1] == 'restore':
        print('Restored:', restore(sys.argv[2]))
    else:
        print('Backup created:', backup())
```

## 9. seed_new_features.py (new)

```python
"""Add small demo data for the new tables (labels, links, watchers, snapshots).

Safe to run many times - it only adds what is missing.
Run after:  flask db upgrade
Usage:      python seed_new_features.py
"""

from app import create_app
from extensions import db
from models.project import Project
from models.issue import Issue
from models.user import User
from models.sprint import Sprint
from models.label import Label
from models.issue_link import IssueLink, IssueWatcher
from services.sprint_snapshot_service import SprintSnapshotService

DEMO_LABELS = [('login', '#EF4444'), ('ui', '#3B82F6'), ('urgent', '#F59E0B')]


def main():
    app = create_app()
    with app.app_context():
        user = User.query.order_by(User.id).first()
        for project in Project.query.all():
            labels = []
            for name, color in DEMO_LABELS:
                label = Label.query.filter_by(project_id=project.id, name=name).first()
                if label is None:
                    label = Label(project_id=project.id, name=name, color=color)
                    db.session.add(label)
                labels.append(label)
            db.session.flush()

            issues = (Issue.query.filter_by(project_id=project.id)
                      .order_by(Issue.id).limit(2).all())
            for issue, label in zip(issues, labels):
                if label not in issue.labels:
                    issue.labels.append(label)
            if len(issues) == 2:
                exists = IssueLink.query.filter_by(
                    issue_id=issues[0].id, linked_issue_id=issues[1].id,
                    link_type=IssueLink.TYPE_BLOCKS).first()
                if not exists:
                    db.session.add(IssueLink(
                        issue_id=issues[0].id, linked_issue_id=issues[1].id,
                        link_type=IssueLink.TYPE_BLOCKS,
                        created_by_id=user.id if user else None))
            if issues and user and not IssueWatcher.query.filter_by(
                    issue_id=issues[0].id, user_id=user.id).first():
                db.session.add(IssueWatcher(issue_id=issues[0].id, user_id=user.id))
        db.session.commit()

        for sprint in Sprint.query.all():
            SprintSnapshotService.take_snapshot(sprint)
        print('Demo data added for labels, links, watchers and sprint snapshots.')


if __name__ == '__main__':
    main()
```

## 10. tests/test_database_features.py (new)

```python
"""Tests for the new database features: labels, links, watchers, snapshots, soft delete, backup."""

import sqlite3
from datetime import date, timedelta

import pytest
from sqlalchemy.exc import IntegrityError

from extensions import db
from models.label import Label
from models.issue_link import IssueLink, IssueWatcher
from models.snapshot import SprintSnapshot
from services.sprint_snapshot_service import SprintSnapshotService
import backup_db


def test_labels_many_to_many(app, sample_data):
    p, i1, i2 = sample_data['proj1'], sample_data['issue1'], sample_data['issue2']
    bug = Label(project_id=p.id, name='login', color='#FF0000')
    urgent = Label(project_id=p.id, name='urgent')
    i1.labels.extend([bug, urgent])
    i2.labels.append(bug)
    db.session.commit()
    assert {l.name for l in i1.labels} == {'login', 'urgent'}
    assert len(bug.issues) == 2


def test_label_name_unique_per_project(app, sample_data):
    p = sample_data['proj1']
    db.session.add(Label(project_id=p.id, name='dup'))
    db.session.commit()
    db.session.add(Label(project_id=p.id, name='dup'))
    with pytest.raises(IntegrityError):
        db.session.commit()
    db.session.rollback()


def test_issue_link_and_rules(app, sample_data):
    i1, i2 = sample_data['issue1'], sample_data['issue2']
    db.session.add(IssueLink(issue_id=i1.id, linked_issue_id=i2.id,
                             link_type=IssueLink.TYPE_BLOCKS))
    db.session.commit()
    assert i1.links.count() == 1 and i2.incoming_links.count() == 1

    # same link twice is rejected
    db.session.add(IssueLink(issue_id=i1.id, linked_issue_id=i2.id,
                             link_type=IssueLink.TYPE_BLOCKS))
    with pytest.raises(IntegrityError):
        db.session.commit()
    db.session.rollback()

    # an issue cannot link to itself
    db.session.add(IssueLink(issue_id=i1.id, linked_issue_id=i1.id))
    with pytest.raises(IntegrityError):
        db.session.commit()
    db.session.rollback()

    # unknown link type is rejected
    db.session.add(IssueLink(issue_id=i1.id, linked_issue_id=i2.id, link_type='nonsense'))
    with pytest.raises(IntegrityError):
        db.session.commit()
    db.session.rollback()


def test_watchers_unique(app, sample_data):
    i1, dev = sample_data['issue1'], sample_data['dev']
    db.session.add(IssueWatcher(issue_id=i1.id, user_id=dev.id))
    db.session.commit()
    assert i1.watchers.count() == 1
    db.session.add(IssueWatcher(issue_id=i1.id, user_id=dev.id))
    with pytest.raises(IntegrityError):
        db.session.commit()
    db.session.rollback()


def test_soft_delete_and_restore(app, sample_data):
    from models.issue import Issue
    i1 = sample_data['issue1']
    before = Issue.active_query().count()
    i1.soft_delete()
    db.session.commit()
    assert i1.is_deleted
    assert Issue.active_query().count() == before - 1
    assert db.session.get(Issue, i1.id) is not None      # row is still in the table
    i1.restore()
    db.session.commit()
    assert not i1.is_deleted
    assert Issue.active_query().count() == before


def test_sprint_snapshot_and_burndown(app, sample_data):
    sprint, i1 = sample_data['sprint'], sample_data['issue1']
    sprint.start_date = date.today() - timedelta(days=2)
    sprint.end_date = date.today() + timedelta(days=8)
    db.session.commit()

    first = SprintSnapshotService.take_snapshot(sprint, date.today() - timedelta(days=1))
    assert first.total_issues >= 1 and first.done_issues == 0

    i1.status = 'resolved'
    db.session.commit()
    today = SprintSnapshotService.take_snapshot(sprint, date.today())
    assert today.done_issues == 1
    assert today.open_issues == today.total_issues - 1

    # taking the snapshot again on the same day updates it, no duplicate row
    SprintSnapshotService.take_snapshot(sprint, date.today())
    assert SprintSnapshot.query.filter_by(sprint_id=sprint.id).count() == 2

    rows = SprintSnapshotService.get_burndown(sprint)
    assert len(rows) == 2
    assert rows[0]['ideal'] is not None and rows[0]['ideal'] >= rows[1]['ideal']


def test_backup_and_restore(tmp_path):
    db_file = tmp_path / 'app.db'
    conn = sqlite3.connect(db_file)
    conn.execute('create table t (x integer)')
    conn.execute('insert into t values (1)')
    conn.commit()
    conn.close()

    target = backup_db.backup(str(db_file), str(tmp_path / 'backups'))

    conn = sqlite3.connect(db_file)
    conn.execute('delete from t')
    conn.commit()
    conn.close()

    backup_db.restore(target, str(db_file))
    conn = sqlite3.connect(db_file)
    assert conn.execute('select count(*) from t').fetchone()[0] == 1
    conn.close()
```

