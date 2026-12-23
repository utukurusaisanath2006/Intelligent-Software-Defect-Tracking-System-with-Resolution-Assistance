"""NLP / ML layer for IntelliTrack.

Two optional capabilities. Both fall back to the original rule-based behaviour when
scikit-learn or the trained artifact is missing, when loading fails, or when ``USE_ML``
is false in the Flask config.

* Similar / duplicate issues: TF-IDF (word 1-2 grams) + cosine similarity, fitted on the
  issues of the same project and cached until that project's issues change.
* Severity suggestion: TF-IDF + logistic regression with severity-aware class weights,
  trained offline by ``ml/train_severity.py`` and loaded from ``ml_artifacts/``.

Model scores are NOT calibrated probabilities (class re-weighting shifts them), so the UI
calls them "scores" and always presents the result as a suggestion for a human to accept.
"""

import logging
from pathlib import Path

log = logging.getLogger(__name__)

ARTIFACT_PATH = Path(__file__).resolve().parent.parent / 'ml_artifacts' / 'severity_model.joblib'
MAX_DESCRIPTION_CHARS = 2000  # keep identical to ml/train_severity.py (train/serve parity)

_severity_bundle = None
_severity_loaded = False
_index_cache = {}


def issue_text(title, description):
    """Text representation shared by training, similarity search and prediction."""
    return f"{title or ''} {(description or '')[:MAX_DESCRIPTION_CHARS]}".strip()


def is_enabled():
    """ML can be switched off with USE_ML=false (environment) or app.config['USE_ML'] = False."""
    try:
        from flask import current_app, has_app_context
        if has_app_context():
            return bool(current_app.config.get('USE_ML', True))
    except Exception:  # pragma: no cover - defensive
        pass
    return True


# ------------------------------------------------------------------ similarity
def _build_vectorizer(n_docs):
    from sklearn.feature_extraction.text import TfidfVectorizer
    return TfidfVectorizer(
        ngram_range=(1, 2),
        sublinear_tf=True,
        stop_words='english',
        strip_accents='unicode',
        min_df=2 if n_docs >= 200 else 1,
        max_df=0.5 if n_docs >= 20 else 1.0,
    )


def _project_index(project_id):
    """Fitted TF-IDF index for one project, cached until its issues change."""
    from sqlalchemy import func
    from extensions import db
    from models.issue import Issue

    count, newest = db.session.query(func.count(Issue.id), func.max(Issue.updated_at)) \
        .filter(Issue.project_id == project_id).one()
    key = (project_id, count, newest)
    hit = _index_cache.get(project_id)
    if hit and hit[0] == key:
        return hit[1]

    rows = Issue.query.with_entities(Issue.id, Issue.title, Issue.description) \
        .filter(Issue.project_id == project_id).all()
    index = None
    if len(rows) >= 2:
        vec = _build_vectorizer(len(rows))
        try:
            matrix = vec.fit_transform([issue_text(r.title, r.description) for r in rows])
            index = (vec, matrix, [r.id for r in rows])
        except ValueError:  # empty vocabulary (only stop words)
            index = None
    _index_cache[project_id] = (key, index)
    return index


def find_similar(issue, limit=5, min_score=0.08):
    """Return ``[(issue_id, cosine_score), ...]`` most similar to ``issue`` in its project.

    ``min_score`` decides which tickets qualify; ``duplicate_ranker`` decides their order.
    Returns ``None`` when ML is unavailable so the caller can fall back to keyword search.
    """
    if not is_enabled():
        return None
    try:
        index = _project_index(issue.project_id)
        if index is None:
            return []
        vec, matrix, ids = index
        query = vec.transform([issue_text(issue.title, issue.description)])
        scores = (matrix @ query.T).toarray().ravel()
        out = []
        for i in scores.argsort()[::-1]:
            if ids[i] == issue.id:
                continue
            if scores[i] < min_score:
                break
            out.append((ids[i], float(scores[i])))
        if len(out) > 1:
            out = _rerank(issue, out)
        return out[:limit]
    except Exception:
        log.exception('ML similarity failed; falling back to keyword search')
        return None


def _rerank(issue, matches):
    """Put ``matches`` in the duplicate ranker's order; unchanged if it is unavailable."""
    from extensions import utcnow
    from models.issue import Issue
    from services import duplicate_ranker

    others = Issue.query.with_entities(Issue.id, Issue.title, Issue.description, Issue.created_at) \
        .filter(Issue.project_id == issue.project_id, Issue.id != issue.id).all()
    order = duplicate_ranker.rank(issue.title, issue.description, issue.created_at or utcnow(),
                                  [tuple(r) for r in others])
    if order is None:
        return matches
    position = {issue_id: i for i, issue_id in enumerate(order)}
    return sorted(matches, key=lambda m: position.get(m[0], len(position)))


def similarity_scores(issue):
    """Return ``{issue_id: cosine_score}`` for every other issue in ``issue``'s project.

    Used by auto-assignment to measure how close a developer's past work is to a new issue.
    Returns ``None`` when ML is unavailable so the caller can use its rule-based fallback.
    """
    if not is_enabled():
        return None
    try:
        index = _project_index(issue.project_id)
        if index is None:
            return {}
        vec, matrix, ids = index
        query = vec.transform([issue_text(issue.title, issue.description)])
        scores = (matrix @ query.T).toarray().ravel()
        return {iid: float(s) for iid, s in zip(ids, scores) if iid != issue.id}
    except Exception:
        log.exception('ML similarity scoring failed; assignment uses category fallback')
        return None


# -------------------------------------------------------------------- severity
def _load_severity():
    global _severity_bundle, _severity_loaded
    if _severity_loaded:
        return _severity_bundle
    _severity_loaded = True
    try:
        if ARTIFACT_PATH.exists():
            import joblib
            _severity_bundle = joblib.load(ARTIFACT_PATH)
    except Exception:
        log.exception('Could not load severity model; using rules only')
        _severity_bundle = None
    return _severity_bundle


def predict_severity(title, description):
    """Return ``{'severity', 'score', 'probabilities', 'model'}`` or ``None`` if unavailable."""
    if not is_enabled():
        return None
    bundle = _load_severity()
    if not bundle:
        return None
    try:
        pipeline = bundle['pipeline']
        proba = pipeline.predict_proba([issue_text(title, description)])[0]
        labels = [bundle['labels'][int(c)] for c in pipeline.classes_]
        best = int(proba.argmax())
        return {
            'severity': labels[best],
            'score': float(proba[best]),
            'probabilities': {l: round(float(p), 3) for l, p in zip(labels, proba)},
            'model': bundle['metadata'].get('name', 'severity model'),
        }
    except Exception:
        log.exception('Severity prediction failed; using rules only')
        return None


def model_info():
    """Metadata of the loaded severity model (training data, weights, test metrics) or ``None``."""
    bundle = _load_severity()
    return bundle.get('metadata') if bundle else None
