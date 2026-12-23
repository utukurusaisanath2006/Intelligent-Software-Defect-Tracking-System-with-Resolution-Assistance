"""Capture daily sprint totals and format burndown chart data."""

from datetime import date as date_cls

from extensions import db
from models.issue import Issue
from models.snapshot import SprintSnapshot


DONE_STATUSES = [Issue.STATUS_RESOLVED, Issue.STATUS_CLOSED]


class SprintSnapshotService:
    """Persistence and query helpers for sprint history."""

    @staticmethod
    def take_snapshot(sprint, day=None):
        """Create or refresh one snapshot for the given sprint and day."""
        day = day or date_cls.today()
        issues = Issue.query.filter(Issue.sprint_id == sprint.id)
        total = issues.count()
        done = issues.filter(Issue.status.in_(DONE_STATUSES)).count()

        snapshot = SprintSnapshot.query.filter_by(
            sprint_id=sprint.id,
            snapshot_date=day,
        ).first()
        if snapshot is None:
            snapshot = SprintSnapshot(sprint_id=sprint.id, snapshot_date=day)
            db.session.add(snapshot)

        snapshot.total_issues = total
        snapshot.done_issues = done
        snapshot.open_issues = total - done
        db.session.commit()
        return snapshot

    @staticmethod
    def get_burndown(sprint):
        """Return saved daily counts and an ideal line when sprint dates allow it."""
        snapshots = (
            SprintSnapshot.query.filter_by(sprint_id=sprint.id)
            .order_by(SprintSnapshot.snapshot_date)
            .all()
        )
        if not snapshots:
            return []

        first_open = snapshots[0].open_issues
        can_draw_ideal = (
            sprint.start_date
            and sprint.end_date
            and sprint.end_date > sprint.start_date
        )
        span = (sprint.end_date - sprint.start_date).days if can_draw_ideal else None
        rows = []
        for snapshot in snapshots:
            row = {
                'date': snapshot.snapshot_date.isoformat(),
                'total': snapshot.total_issues,
                'open': snapshot.open_issues,
                'done': snapshot.done_issues,
                'ideal': None,
            }
            if can_draw_ideal:
                passed = (snapshot.snapshot_date - sprint.start_date).days
                row['ideal'] = round(max(0, first_open * (1 - passed / span)), 1)
            rows.append(row)
        return rows
