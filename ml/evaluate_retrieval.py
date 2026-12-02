"""Evaluate duplicate / related-issue retrieval on real data.

For every known duplicate pair in GitBugs, ask: does the search for the newer report return
its known duplicate in the top-k results?  Compared: the previous keyword (ILIKE) matcher
versus TF-IDF cosine similarity (the method used by services/ml_service.py).

Usage (from the repository root):
    python ml/evaluate_retrieval.py <path-to-gitbugs-clone>
Writes ml_artifacts/retrieval_metrics.json
"""
import json
import sys
import warnings
from pathlib import Path

import numpy as np
import pandas as pd
from sklearn.feature_extraction.text import TfidfVectorizer

warnings.filterwarnings('ignore')
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from services.ml_service import issue_text  # noqa: E402  (same text as production)

PROJECTS = {
    'hadoop': ('hadoop/hadoop_bugs.csv', 'hadoop/hadoop_bugs-combined.csv'),
    'hbase': ('hbase/hbase_bugs.csv', 'hbase/hbase_bugs-combined.csv'),
    'spark': ('spark/spark_bugs.csv', 'spark/spark_bugs-combined.csv'),
    'cassandra': ('cassandra/cassandra_bugs.csv', 'cassandra/cassandra_bugs-combined.csv'),
}
OUT = Path(__file__).resolve().parent.parent / 'ml_artifacts' / 'retrieval_metrics.json'


def keyword_topk(df, qi, k):
    """Mimics the original IssueService.get_similar_issues (ILIKE on up to 5 title words > 3 chars,
    newest first, limit k)."""
    kws = [w for w in df['s_lower'].iat[qi].split() if len(w) > 3][:5]
    if not kws:
        return set()
    mask = np.zeros(len(df), dtype=bool)
    for kw in kws:
        mask |= df['s_lower'].str.contains(kw, regex=False).values | df['d_lower'].str.contains(kw, regex=False).values
    mask[qi] = False
    idx = np.flatnonzero(mask)
    idx = idx[np.argsort(-df['created_ts'].values[idx], kind='stable')]
    return set(idx[:k])


def evaluate(root, name):
    issues_csv, pairs_csv = PROJECTS[name]
    df = pd.read_csv(Path(root) / issues_csv, low_memory=False)
    df['Summary'] = df['Summary'].fillna('')
    df['Description'] = df['Description'].fillna('')
    df['text'] = [issue_text(t, d) for t, d in zip(df['Summary'], df['Description'])]
    df['s_lower'], df['d_lower'] = df['Summary'].str.lower(), df['Description'].str.lower()
    df['created_ts'] = pd.to_datetime(df['Created'], errors='coerce', format='mixed').fillna(pd.Timestamp(0)).astype('int64').values
    pairs = pd.read_csv(Path(root) / pairs_csv)
    id2i = {int(v): i for i, v in enumerate(df['Issue id'])}

    vec = TfidfVectorizer(ngram_range=(1, 2), sublinear_tf=True, stop_words='english',
                          min_df=2, max_df=0.5, strip_accents='unicode')
    sims = (lambda X: (X @ X.T).tocsr())(vec.fit_transform(df['text']))
    hits = {'keyword@5': 0, 'tfidf@1': 0, 'tfidf@5': 0, 'tfidf@10': 0}
    n = 0
    for a, b in zip(pairs['Issue id'], pairs['Duplicate id']):
        try:
            qi = id2i[int(str(a).strip())]
        except (KeyError, ValueError):
            continue
        targets = {id2i[int(x)] for x in str(b).replace(' ', '').split(',') if x.isdigit() and int(x) in id2i}
        if not targets:
            continue
        n += 1
        row = sims.getrow(qi).toarray().ravel()
        row[qi] = -1
        top = list(np.argsort(-row)[:10])
        hits['keyword@5'] += int(bool(targets & keyword_topk(df, qi, 5)))
        hits['tfidf@1'] += int(bool(targets & set(top[:1])))
        hits['tfidf@5'] += int(bool(targets & set(top[:5])))
        hits['tfidf@10'] += int(bool(targets & set(top[:10])))
    return n, hits


def main(root):
    total, total_hits, per_project = 0, {}, {}
    for name in PROJECTS:
        n, h = evaluate(root, name)
        per_project[name] = {'pairs': n, **{k: round(v / n, 3) for k, v in h.items()}}
        total += n
        for k, v in h.items():
            total_hits[k] = total_hits.get(k, 0) + v
        print(name, per_project[name])
    overall = {'pairs': total, **{k: round(v / total, 3) for k, v in total_hits.items()}}
    print('ALL', overall)
    OUT.parent.mkdir(exist_ok=True)
    OUT.write_text(json.dumps({'overall': overall, 'per_project': per_project,
                               'note': 'recall of the known duplicate among the top-k results'}, indent=2))


if __name__ == '__main__':
    main(sys.argv[1])
