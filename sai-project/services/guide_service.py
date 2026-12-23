"""Read-only data for the "Guide me" walkthrough: which tickets to offer, and hints from history."""

from models.assignment import AssignmentLock, TransferRequest
from models.issue import Issue
from services.assignment_service import AssignmentService
from services.resolution_assistant import ResolutionAssistant
from services.transfer_service import TransferService

MAX_TICKETS = 5
MAX_FIXES = 3
MIN_SIMILARITY = 0.1


def _brief(issues):
    return [{'key': i.issue_key, 'title': i.title} for i in issues[:MAX_TICKETS]]


def _movable(issue):
    """A transfer or hand-over can be requested: not locked and nothing already pending."""
    return (AssignmentLock.query.filter_by(issue_id=issue.id).first() is None
            and TransferRequest.query.filter_by(
                issue_id=issue.id, status=TransferRequest.STATUS_PENDING).first() is None)


def ticket_choices(user):
    """Tickets each developer guide can be run on. Empty for other roles."""
    choices = {'understand': [], 'handover': [], 'ask': []}
    if not user.is_developer:
        return choices

    project_ids = [m.project_id for m in user.memberships]
    if not project_ids:
        return choices

    assigned = Issue.query.filter(
        Issue.project_id.in_(project_ids),
        Issue.assignee_id.isnot(None),
        Issue.status.notin_([Issue.STATUS_RESOLVED, Issue.STATUS_CLOSED]),
    ).order_by(Issue.updated_at.desc()).all()
    mine = [i for i in assigned if i.assignee_id == user.id]
    theirs = [i for i in assigned if i.assignee_id != user.id]

    choices['understand'] = _brief(mine)
    choices['handover'] = _brief(
        [i for i in mine if _movable(i) and TransferService.transfer_targets(i)])
    choices['ask'] = _brief([i for i in theirs if _movable(i)])
    return choices


def ticket_hints(issue, user):
    """Past fixes for a similar ticket and, for developers and admins, who else fits it."""
    similar = ResolutionAssistant.find_similar_issues(
        project_id=issue.project_id,
        title=issue.title,
        description=issue.description or '',
        exclude_issue_id=issue.id,
        top_k=20,
        threshold=MIN_SIMILARITY,
    )
    hints = {
        'past_fixes': [
            {'key': s['key'], 'title': s['title'], 'notes': s['resolution_notes']}
            for s in similar if s['resolution_notes']
        ][:MAX_FIXES],
        'teammate': None,
        'my_fit': None,
    }
    if user.is_reporter:
        return hints

    ranking = AssignmentService.rank(issue)
    for position, entry in enumerate(ranking, start=1):
        if entry['user'].id == user.id:
            hints['my_fit'] = {'position': position, 'of': len(ranking), 'reason': entry['reason']}
        if hints['teammate'] is None and entry['user'].id not in (user.id, issue.assignee_id):
            hints['teammate'] = {'id': entry['user'].id, 'name': entry['user'].full_name,
                                 'reason': entry['reason']}
    return hints
