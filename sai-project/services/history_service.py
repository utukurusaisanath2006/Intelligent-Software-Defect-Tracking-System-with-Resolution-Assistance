"""Similarity index: previously solved tickets that resemble this one, who solved them, and how fast.

Similarity is the TF-IDF model in ``ml_service``. A solve counts as slow when it took longer
than the team's typical time for that severity.
"""

from statistics import median

from models.activity import Activity
from models.issue import Issue
from services import ml_service

MIN_SIMILARITY = 0.15
MIN_SAMPLES = 3  # solved tickets of a severity before the team's own median replaces the SLA target
SOLVED = (Issue.STATUS_RESOLVED, Issue.STATUS_CLOSED)


def solve_hours(issue):
    """Hours from the last assignment (or creation) to resolution."""
    assigned = (Activity.query.filter(
        Activity.issue_id == issue.id,
        Activity.field_name == 'assignee',
        Activity.created_at <= issue.resolved_at,
    ).order_by(Activity.created_at.desc()).first())
    start = assigned.created_at if assigned else issue.created_at
    return max((issue.resolved_at - start).total_seconds() / 3600, 0.0)


def typical_hours(severity):
    """Median solve time of the team for this severity, or the SLA target while history is thin."""
    solved = Issue.query.filter(
        Issue.severity == severity,
        Issue.status.in_(SOLVED),
        Issue.resolved_at.isnot(None),
    ).all()
    if len(solved) < MIN_SAMPLES:
        return Issue.SLA_HOURS.get(severity, 168)
    return median(solve_hours(i) for i in solved)


def solved_matches(issue, limit=5):
    """Solved tickets in the same project most similar to ``issue``, best match first."""
    scores = ml_service.similarity_scores(issue) or {}
    close = {iid: score for iid, score in scores.items() if score >= MIN_SIMILARITY}
    if not close:
        return []

    solved = Issue.query.filter(
        Issue.id.in_(close),
        Issue.status.in_(SOLVED),
        Issue.resolved_at.isnot(None),
        Issue.assignee_id.isnot(None),
    ).all()
    solved.sort(key=lambda i: -close[i.id])

    typical = {}
    matches = []
    for past in solved[:limit]:
        if past.severity not in typical:
            typical[past.severity] = typical_hours(past.severity)
        hours = solve_hours(past)
        matches.append({
            'issue': past,
            'similarity': close[past.id],
            'solver': past.assignee,
            'hours': hours,
            'typical_hours': typical[past.severity],
            'slow': hours > typical[past.severity],
        })
    return matches


def solver_records(issue):
    """``{developer_id: {'key', 'slow'}}`` judged over all similar tickets that developer solved.

    A developer is slow when, on average, they took longer than typical on them.
    """
    ratios, keys = {}, {}
    for match in solved_matches(issue):
        dev_id = match['solver'].id
        ratios.setdefault(dev_id, []).append(match['hours'] / match['typical_hours']
                                             if match['typical_hours'] else 1.0)
        keys.setdefault(dev_id, match['issue'].issue_key)
    return {dev_id: {'key': keys[dev_id], 'slow': sum(r) / len(r) > 1.0}
            for dev_id, r in ratios.items()}


def verdicts(issue, matches, ranking):
    """For each earlier solver: is this ticket worth giving back to them, and why.

    ``ranking`` is ``AssignmentService.rank(issue)``, so the answer agrees with auto-assignment.
    """
    records = solver_records(issue)
    ranked_ids = [r['user'].id for r in ranking]
    out, seen = [], set()
    for match in matches:
        solver = match['solver']
        if solver.id in seen:
            continue
        seen.add(solver.id)

        key = match['issue'].issue_key
        took = f"{match['hours']:.0f}h against a typical {match['typical_hours']:.0f}h"
        give = False
        if solver.id not in ranked_ids:
            reason = 'They are no longer an active developer on this project.'
        elif records[solver.id]['slow']:
            reason = f'They took longer than usual on similar tickets ({key}: {took}).'
        elif ranked_ids[0] != solver.id:
            reason = (f"They solved {key} in time, but {ranking[0]['user'].full_name} "
                      f"is a better fit with today's workload.")
        else:
            give = True
            reason = f'They solved {key} in time ({took}) and are the best fit now.'
        if not give and ranking and ranked_ids[0] != solver.id:
            reason += f" Suggested instead: {ranking[0]['user'].full_name}."
        out.append({'solver': solver, 'give': give, 'reason': reason})
    return out
