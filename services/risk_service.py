"""ML risk analysis for one issue, packaged for the issue page's step-by-step panel.

Every number here is computed from the real models and data; the page only animates how it
is revealed. Steps:

1. Read the report       - words analysed.
2. Severity model        - probability per severity from the trained text model.
3. Escalation rules      - explicit critical indicators (crash, production, outage...).
4. Ticket comparison     - TF-IDF similarity against every other ticket in the project.
5. Team workload         - the auto-assignment ranking (free capacity + past-work match).
6. Risk verdict          - one 0-100 score and a level.

Risk score: the model's expected severity, ``100 * sum(p(level) * weight(level))`` with
weights critical 1.0, major 0.66, minor 0.33, trivial 0. An explicit critical indicator sets a
floor of 80. Without the model, the score comes from the issue's stored severity.
"""

from models.issue import Issue

SEVERITY_ORDER = [Issue.SEV_CRITICAL, Issue.SEV_MAJOR, Issue.SEV_MINOR, Issue.SEV_TRIVIAL]
SEVERITY_RISK_WEIGHT = {Issue.SEV_CRITICAL: 1.0, Issue.SEV_MAJOR: 0.66, Issue.SEV_MINOR: 0.33, Issue.SEV_TRIVIAL: 0.0}
FALLBACK_SCORE = {Issue.SEV_CRITICAL: 90, Issue.SEV_MAJOR: 65, Issue.SEV_MINOR: 40, Issue.SEV_TRIVIAL: 15}
ESCALATION_FLOOR = 80
DUPLICATE_THRESHOLD = 0.15

LEVELS = [  # (minimum score, label, css key)
    (75, 'Critical risk', 'critical'),
    (50, 'High risk', 'high'),
    (25, 'Moderate risk', 'moderate'),
    (0, 'Low risk', 'low'),
]


def risk_level(score):
    for minimum, label, key in LEVELS:
        if score >= minimum:
            return label, key
    return LEVELS[-1][1], LEVELS[-1][2]


def analyze(issue, classification, ranking):
    """Build the risk analysis. ``classification`` and ``ranking`` are reused from the caller."""
    from services import ml_service
    from services.classification_service import ClassificationService

    text = f"{issue.title} {issue.description or ''}"
    lowered = text.lower()

    # 2. severity model
    ml = classification.get('ml_severity') if classification else None
    probabilities = None
    if ml and ml.get('probabilities'):
        probabilities = [
            {'severity': s, 'probability': float(ml['probabilities'].get(s, 0.0))} for s in SEVERITY_ORDER
        ]

    # 3. escalation
    critical_hits = [kw for kw in ClassificationService.SEVERITY_KEYWORDS['critical'] if kw in lowered]

    # 4. ticket comparison
    scores = ml_service.similarity_scores(issue)
    compared = 0
    nearest = []
    if scores:
        compared = len(scores)
        top = sorted(scores.items(), key=lambda kv: kv[1], reverse=True)[:3]
        by_id = {i.id: i for i in Issue.query.filter(Issue.id.in_([iid for iid, _ in top])).all()}
        for iid, score in top:
            other = by_id.get(iid)
            if other is None or score <= 0:
                continue
            nearest.append({
                'key': other.issue_key,
                'title': other.title,
                'similarity': round(score, 3),
                'severity': other.severity,
                'status': other.status_display if hasattr(other, 'status_display') else other.status,
                'duplicate': score >= DUPLICATE_THRESHOLD,
            })
    duplicates = sum(1 for s in (scores or {}).values() if s >= DUPLICATE_THRESHOLD)

    # 5. team workload
    team = [
        {
            'name': r['user'].full_name,
            'load': r['load'],
            'open_count': r['open_count'],
            'match': r['expertise'],
            'fit': r['score'],
            'assigned': r['user'].id == issue.assignee_id,
        }
        for r in (ranking or [])
    ]

    # 6. verdict
    if probabilities:
        score = round(100 * sum(p['probability'] * SEVERITY_RISK_WEIGHT[p['severity']] for p in probabilities))
        basis = 'model'
    else:
        score = FALLBACK_SCORE.get(issue.severity, 40)
        basis = 'stored severity'
    escalated = bool(critical_hits) and score < ESCALATION_FLOOR
    if critical_hits:
        score = max(score, ESCALATION_FLOOR)
    score = max(0, min(100, int(score)))
    label, level = risk_level(score)

    factors = []
    if probabilities:
        best = max(probabilities, key=lambda p: p['probability'])
        factors.append(f"Severity model leans {best['severity']} ({best['probability']:.0%}).")
    else:
        factors.append(f'Severity model unavailable; using the stored severity ({issue.severity}).')
    if critical_hits:
        factors.append(f"Critical indicators: {', '.join(critical_hits[:4])}"
                       + (f' (raised the score to {ESCALATION_FLOOR}).' if escalated else '.'))
    if duplicates:
        factors.append(f'{duplicates} similar ticket{"s" if duplicates != 1 else ""} found; check for a duplicate.')
    elif compared:
        factors.append(f'No close match among {compared} tickets: likely a new problem.')
    assigned = next((t for t in team if t['assigned']), None)
    if assigned:
        factors.append(f"Owned by {assigned['name']} (workload {assigned['load']:g}).")
    elif team:
        factors.append(f"Best fit to own it: {team[0]['name']}.")

    return {
        'words': len(text.split()),
        'probabilities': probabilities,
        'model_name': ml.get('model') if ml else None,
        'critical_hits': critical_hits,
        'escalated': escalated,
        'compared': compared,
        'nearest': nearest,
        'duplicates': duplicates,
        'team': team,
        'score': score,
        'basis': basis,
        'label': label,
        'level': level,
        'severity': issue.severity,
        'priority': issue.priority,
        'factors': factors,
    }
