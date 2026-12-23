"""Workload-aware auto-assignment.

Picks the developer for a new issue by combining two signals, both explainable:

* Availability - how much open work each developer already carries, weighted by the
  severity of each issue and by how much of the work is still in their hands
  (an issue waiting in QA costs a developer far less than one in progress).
* Expertise   - how close the developer's past issues in the same project are to the new
  one. With ML on this is the TF-IDF cosine similarity from ``ml_service``; with ML off it
  falls back to the share of the developer's past issues in the same category.

Critical issues lean harder on availability: getting someone free on it fast matters more
than finding the perfect specialist.
"""

from extensions import db
from models.issue import Issue
from models.project import ProjectMembership
from models.user import User

SEVERITY_WEIGHT = {
    Issue.SEV_CRITICAL: 5.0,
    Issue.SEV_MAJOR: 3.0,
    Issue.SEV_MINOR: 2.0,
    Issue.SEV_TRIVIAL: 1.0,
}

# Share of an issue's weight that still sits with the developer at each status.
STATUS_LOAD = {
    Issue.STATUS_ASSIGNED: 1.0,
    Issue.STATUS_IN_PROGRESS: 1.0,
    Issue.STATUS_REOPENED: 1.0,
    Issue.STATUS_CODE_REVIEW: 0.6,
    Issue.STATUS_QA_VERIFICATION: 0.3,
}

# When someone has solved a similar ticket before, this share of every score comes from that
# record: in time (1.0), no record (0.5), slower than typical (0.0).
HISTORY_WEIGHT = 0.4

# Text similarity below this is noise, not experience.
EXPERTISE_FLOOR = 0.05

# (expertise weight, availability weight)
WEIGHTS_DEFAULT = (0.55, 0.45)
WEIGHTS_CRITICAL = (0.35, 0.65)


class AssignmentService:
    """Ranks developers for an issue and assigns the best one."""

    @staticmethod
    def candidates(project_id):
        """Active developers who are members of the project."""
        return (
            User.query.join(ProjectMembership, ProjectMembership.user_id == User.id)
            .filter(
                ProjectMembership.project_id == project_id,
                User.role == User.ROLE_DEVELOPER,
                User.is_active.is_(True),
            )
            .order_by(User.id)
            .all()
        )

    @staticmethod
    def workload(user_id, exclude_issue_id=None):
        """Return ``(weighted_load, open_issue_count)`` for a developer."""
        query = Issue.query.with_entities(Issue.severity, Issue.status).filter(
            Issue.assignee_id == user_id,
            Issue.status.in_(list(STATUS_LOAD)),
        )
        if exclude_issue_id is not None:
            query = query.filter(Issue.id != exclude_issue_id)
        rows = query.all()
        load = sum(SEVERITY_WEIGHT.get(sev, 2.0) * STATUS_LOAD[status] for sev, status in rows)
        return round(load, 2), len(rows)

    @classmethod
    def _expertise(cls, issue, developers):
        """Return ``({dev_id: score 0..1}, method)``."""
        history = Issue.query.with_entities(Issue.id, Issue.assignee_id, Issue.category).filter(
            Issue.project_id == issue.project_id,
            Issue.assignee_id.in_([d.id for d in developers]),
            Issue.id != issue.id,
        ).all()

        from services import ml_service
        scores = ml_service.similarity_scores(issue)
        if scores is not None:
            best = {d.id: 0.0 for d in developers}
            for iid, dev_id, _cat in history:
                best[dev_id] = max(best[dev_id], scores.get(iid, 0.0))
            return best, 'ml'

        totals = {d.id: 0 for d in developers}
        same = {d.id: 0 for d in developers}
        for _iid, dev_id, cat in history:
            totals[dev_id] += 1
            if cat and cat == issue.category:
                same[dev_id] += 1
        return {d: (same[d] / totals[d] if totals[d] else 0.0) for d in totals}, 'category'

    @classmethod
    def rank(cls, issue):
        """Rank candidate developers for ``issue``, best first.

        Each entry: ``{'user', 'score', 'load', 'open_count', 'expertise', 'method', 'reason'}``.
        """
        developers = cls.candidates(issue.project_id)
        if not developers:
            return []

        expertise, method = cls._expertise(issue, developers)
        if method == 'ml':
            expertise = {d: (s if s >= EXPERTISE_FLOOR else 0.0) for d, s in expertise.items()}
        from services import history_service
        records = history_service.solver_records(issue)
        for dev_id, record in records.items():
            if record['slow'] and dev_id in expertise:
                expertise[dev_id] = 0.0  # a slow earlier fix is no reason to send it back

        loads = {d.id: cls.workload(d.id, exclude_issue_id=issue.id) for d in developers}
        max_load = max(l for l, _ in loads.values())
        max_exp = max(expertise.values())
        w_exp, w_avail = WEIGHTS_CRITICAL if issue.severity == Issue.SEV_CRITICAL else WEIGHTS_DEFAULT

        ranked = []
        for d in developers:
            load, open_count = loads[d.id]
            availability = 1.0 - (load / max_load) if max_load > 0 else 1.0
            exp_norm = expertise[d.id] / max_exp if max_exp > 0 else 0.0
            score = w_exp * exp_norm + w_avail * availability
            record = records.get(d.id)
            if records:
                standing = 0.5 if record is None else (0.0 if record['slow'] else 1.0)
                score = (1 - HISTORY_WEIGHT) * score + HISTORY_WEIGHT * standing
            match_label = 'past-work match' if method == 'ml' else 'same-category history'
            history = ''
            if record:
                history = (f", took longer than usual on similar {record['key']}" if record['slow']
                           else f", solved similar {record['key']} before")
            ranked.append({
                'user': d,
                'score': round(score, 3),
                'load': load,
                'open_count': open_count,
                'expertise': round(expertise[d.id], 3),
                'method': method,
                'reason': (
                    f"workload {load:g} across {open_count} open issue{'s' if open_count != 1 else ''}, "
                    f"{match_label} {expertise[d.id]:.2f}{history}"
                ),
            })

        ranked.sort(key=lambda r: (-r['score'], r['load'], r['open_count'], r['user'].id))
        return ranked

    @classmethod
    def auto_assign(cls, issue, actor):
        """Assign ``issue`` to the best-ranked developer atomically. Returns the ranking entry or ``None``."""
        try:
            q = db.session.query(Issue).filter(Issue.id == issue.id)
            if db.engine.dialect.name == 'postgresql':
                q = q.with_for_update()
            locked_issue = q.first()
            if not locked_issue or locked_issue.assignee_id:
                return None

            ranked = cls.rank(locked_issue)
            if not ranked:
                return None
            best = ranked[0]

            from services.issue_service import IssueService
            IssueService.assign_issue(
                locked_issue,
                best['user'],
                actor=actor,
                details=(
                    f"Auto-assigned to {best['user'].full_name} by IntelliTrack "
                    f"({best['reason']}; {len(ranked)} developer{'s' if len(ranked) != 1 else ''} compared)"
                ),
            )
            return best
        except Exception:
            db.session.rollback()
            raise
