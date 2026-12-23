"""Train and evaluate the duplicate-suggestion re-ranker on real data.

For every known duplicate pair in GitBugs where the other report is older, the search gets
only older tickets as candidates, as in the app. The weights are learned on half of the
pairs and scored on the other half; the saved model is then fitted on all of them.

Usage (from the repository root):
    python ml/train_ranker.py <path-to-gitbugs-clone>
Writes ml_artifacts/duplicate_ranker.json
"""
import json
import sys
import warnings
from pathlib import Path

import numpy as np
import pandas as pd
from sklearn.linear_model import LogisticRegression
from sklearn.preprocessing import StandardScaler

warnings.filterwarnings('ignore')
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from services.duplicate_ranker import MODEL_PATH, TextScorer, features  # noqa: E402  (same code as the app)
from services.ml_service import _build_vectorizer, issue_text  # noqa: E402

PROJECTS = ('hadoop', 'hbase', 'spark', 'cassandra')


def queries(root, name):
    """Yield ``(candidate_indices, matrix, is_duplicate, targets, tfidf_top10)`` per pair."""
    df = pd.read_csv(Path(root) / name / f'{name}_bugs.csv', low_memory=False) \
        .fillna({'Summary': '', 'Description': ''})
    pairs = pd.read_csv(Path(root) / name / f'{name}_bugs-combined.csv')
    index = {int(v): i for i, v in enumerate(df['Issue id'])}
    created = pd.to_datetime(df['Created'], errors='coerce', format='mixed', utc=True)
    days = ((created - pd.Timestamp('2000-01-01', tz='UTC')).dt.total_seconds() / 86400).fillna(0).values

    scorer = TextScorer(df['Summary'], df['Description'])
    plain = _build_vectorizer(len(df)).fit_transform(
        [issue_text(t, d) for t, d in zip(df['Summary'], df['Description'])])

    for a, b in zip(pairs['Issue id'], pairs['Duplicate id']):
        try:
            i = index[int(str(a).strip())]
        except (KeyError, ValueError):
            continue
        older = days < days[i]
        targets = {index[int(x)] for x in str(b).replace(' ', '').split(',') if x.isdigit() and int(x) in index}
        if not any(older[t] for t in targets):
            continue
        cosine = (plain @ plain[i].T).toarray().ravel()
        top = np.argsort(-np.where(older, cosine, -1), kind='stable')[:10]
        candidates, matrix = features(scorer, i, older, days)
        yield candidates, matrix, np.array([c in targets for c in candidates]), targets, top


def fit(rows):
    matrix = np.vstack([r[1] for r in rows])
    labels = np.concatenate([r[2] for r in rows])
    scaler = StandardScaler().fit(matrix)
    model = LogisticRegression(max_iter=3000).fit(scaler.transform(matrix), labels)
    return {'mean': scaler.mean_.tolist(), 'scale': scaler.scale_.tolist(), 'coef': model.coef_[0].tolist()}


def recall(orders, rows):
    return {f'top{k}': round(float(np.mean([bool(r[3] & set(o[:k])) for o, r in zip(orders, rows)])), 3)
            for k in (1, 5, 10)}


def main(root):
    rows = []
    for name in PROJECTS:
        rows.extend(queries(root, name))
        print(name, 'done,', len(rows), 'pairs so far', flush=True)

    order = np.random.RandomState(42).permutation(len(rows))
    train, test = order[:len(rows) // 2], order[len(rows) // 2:]
    weights = fit([rows[i] for i in train])
    held = [rows[i] for i in test]
    ranked = [r[0][np.argsort(-((r[1] - np.array(weights['mean'])) / np.array(weights['scale']))
                              @ np.array(weights['coef']), kind='stable')] for r in held]
    report = {
        'pairs': len(rows),
        'test_pairs': len(test),
        'tfidf_cosine': recall([r[4] for r in held], held),
        'reranked': recall(ranked, held),
    }
    print(json.dumps(report, indent=2))
    MODEL_PATH.write_text(json.dumps({
        **fit(rows), 'evaluation': report,
        'data': 'GitBugs (Patil 2025, CC BY 4.0): Hadoop, HBase, Spark, Cassandra',
    }, indent=2), encoding='utf-8')
    print('saved', MODEL_PATH)


if __name__ == '__main__':
    main(sys.argv[1])
