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
