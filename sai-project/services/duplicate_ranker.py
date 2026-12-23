"""Order duplicate suggestions better than plain TF-IDF cosine similarity.

Six text scores (title-weighted TF-IDF and BM25, title only, character n-grams, full
description) plus how close in time two tickets were reported are combined by a small
logistic regression. ``ml/train_ranker.py`` trains it on real duplicate pairs with the same
code used here, and stores only its weights in ``ml_artifacts/duplicate_ranker.json``.

This module only decides the order. Which tickets are similar enough to show is still
decided by the callers' cosine cut-offs.
"""

import json
import logging
import re
from pathlib import Path

import numpy as np

log = logging.getLogger(__name__)

MODEL_PATH = Path(__file__).resolve().parent.parent / 'ml_artifacts' / 'duplicate_ranker.json'
SHORTLIST = 100

_model = None


def _split_words(text):
    """Add the parts of code blocks and CamelCase names as words of their own."""
    text = re.sub(r'\{(code|noformat)[^}]*\}', ' ', text)
    return re.sub(r'([a-z])([A-Z])', r'\1 \2', text) + ' ' + text


class TextScorer:
    """Six similarity scores between one document and all documents of a fixed set."""

    def __init__(self, titles, descriptions):
        from sklearn.feature_extraction.text import CountVectorizer, TfidfVectorizer

        docs = list(zip((t or '' for t in titles), (d or '' for d in descriptions)))
        n = len(docs)
        limits = {'min_df': 2 if n >= 200 else 1, 'max_df': 0.5 if n >= 20 else 1.0}
        words = {'stop_words': 'english', 'strip_accents': 'unicode'}
        weighted = [f'{t} {t} {t} {d[:4000]}' for t, d in docs]

        def tfidf(texts, **options):
            settings = {'ngram_range': (1, 2), 'sublinear_tf': True, **words, **limits, **options}
            matrix = TfidfVectorizer(**settings).fit_transform(texts)
            return matrix, matrix

        def bm25(texts, k1=1.2, b=0.75):
            counts = CountVectorizer(**words, **limits).fit_transform(texts).tocsr().astype(np.float32)
            length = np.asarray(counts.sum(1)).ravel()
            frequency = np.bincount(counts.indices, minlength=counts.shape[1])
            idf = np.log(1 + (n - frequency + .5) / (frequency + .5))
            weights = counts.copy()
            norm = k1 * (1 - b + b * length / max(length.mean(), 1e-9))
            weights.data = weights.data * (k1 + 1) / (weights.data + np.repeat(norm, np.diff(weights.indptr)))
            queries = counts.copy()
            queries.data = 1 + np.log(queries.data)
            return queries, weights.multiply(idf).tocsr()

        builders = (
            lambda: tfidf(weighted),
            lambda: tfidf([t for t, _ in docs], min_df=1),
            lambda: tfidf([f'{t} {d[:600]}' for t, d in docs],
                          analyzer='char_wb', ngram_range=(3, 5), stop_words=None),
            lambda: bm25(weighted),
            lambda: bm25([f'{t} {d[:8000]}' for t, d in docs]),
            lambda: bm25([_split_words(x) for x in weighted]),
        )
        self.parts = []
        for build in builders:
            try:
                self.parts.append(build())
            except ValueError:  # empty vocabulary (no usable words)
                self.parts.append(None)
        self.size = n

    def scores(self, i):
        """``6 x n`` array; each row is scaled so that the best match (usually itself) is 1."""
        rows = []
        for part in self.parts:
            if part is None:
                rows.append(np.zeros(self.size, dtype=np.float32))
                continue
            queries, documents = part
            row = (queries[i] @ documents.T).toarray().ravel()
            rows.append(row / max(row.max(), 1e-9))
        return np.array(rows, dtype=np.float32)


def features(scorer, i, allowed, days):
    """Feature rows for the best ``SHORTLIST`` allowed candidates of document ``i``.

    ``allowed`` is a boolean mask over the documents and ``days`` their report dates as
    day numbers. Returns ``(candidate_indices, matrix)``.
    """
    scores = scorer.scores(i)
    first_pass = np.where(allowed, scores[0] + scores[2] + scores[5], -np.inf)
    shortlist = np.argsort(-first_pass, kind='stable')[:SHORTLIST]
    shortlist = shortlist[allowed[shortlist]]
    raw = scores[:, shortlist]
    relative = raw / np.maximum(raw.max(1, keepdims=True), 1e-9)
    gap = np.abs(days[shortlist] - days[i])
    return shortlist, np.vstack([raw, relative, np.log1p(gap), np.exp(-gap / 30)]).T


def _load():
    global _model
    if _model is None and MODEL_PATH.exists():
        try:
            data = json.loads(MODEL_PATH.read_text(encoding='utf-8'))
            _model = {k: np.array(data[k]) for k in ('mean', 'scale', 'coef')}
        except (OSError, ValueError, KeyError):
            log.exception('Could not load the duplicate ranker; keeping the TF-IDF order')
    return _model


def rank(title, description, created_at, candidates):
    """Order ``candidates`` ``[(id, title, description, created_at), ...]``, best first.

    Returns ``None`` when there is no model or nothing to compare, so the caller keeps its
    own order.
    """
    if not candidates:
        return []
    model = _load()
    if model is None or not f'{title or ""}{description or ""}'.strip():
        return None
    try:
        scorer = TextScorer([c[1] for c in candidates] + [title],
                            [c[2] for c in candidates] + [description])
        dates = [c[3] or created_at for c in candidates] + [created_at]
        days = np.array([(d - created_at).total_seconds() / 86400 for d in dates])
        allowed = np.ones(len(dates), dtype=bool)
        allowed[-1] = False
        shortlist, matrix = features(scorer, len(candidates), allowed, days)
        value = ((matrix - model['mean']) / model['scale']) @ model['coef']
        order = [candidates[j][0] for j in shortlist[np.argsort(-value, kind='stable')]]
        ranked = set(order)
        return order + [c[0] for c in candidates if c[0] not in ranked]
    except Exception:
        log.exception('Duplicate ranking failed; keeping the TF-IDF order')
        return None
