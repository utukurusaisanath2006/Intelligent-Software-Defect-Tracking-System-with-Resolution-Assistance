"""Train and evaluate the IntelliTrack severity model.

Method (follows the severity-aware weighting plan):
    W_c = (N_max / N_c) ** alpha * S_c
where alpha controls how strongly class rarity counts and S_c encodes how costly it is
to get class c wrong (critical 2.0, major 1.5, minor 1.0, trivial 0.5).

Protocol
    * 60 / 20 / 20 stratified train / validation / test split (seed 42).
    * alpha and C are chosen on the VALIDATION split only (macro-F1).
    * The shipped model is refitted on train + validation with the chosen settings and
      scored exactly once on the untouched TEST split.
    * A leave-one-project-out check estimates how well it transfers to an unseen project.

Data: GitBugs (Patil, 2025, CC BY 4.0), https://github.com/av9ash/gitbugs
Label: Jira priority used as a proxy for severity
    Blocker/Critical -> critical, Major -> major, Minor -> minor, Trivial -> trivial

Usage (from the repository root):
    python ml/train_severity.py <path-to-gitbugs-clone>
Writes ml_artifacts/severity_model.joblib and ml_artifacts/severity_metrics.json
"""
import json
import sys
import warnings
from datetime import date
from pathlib import Path

import joblib
import numpy as np
import pandas as pd
import sklearn
from sklearn.feature_extraction.text import TfidfVectorizer
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import f1_score, precision_recall_fscore_support
from sklearn.model_selection import train_test_split
from sklearn.pipeline import Pipeline

warnings.filterwarnings('ignore')

PROJECTS = {'hadoop': 'hadoop/hadoop_bugs.csv',
            'hbase': 'hbase/hbase_bugs.csv',
            'spark': 'spark/spark_bugs.csv'}
MAP = {'Blocker': 'critical', 'Critical': 'critical', 'Major': 'major',
       'Minor': 'minor', 'Trivial': 'trivial'}
LABELS = ['critical', 'major', 'minor', 'trivial']
S_IMPORTANCE = {'critical': 2.0, 'major': 1.5, 'minor': 1.0, 'trivial': 0.5}
ALPHAS = [0.25, 0.5, 0.75, 1.0]
C_GRID = [1.0, 4.0]
SEED = 42
MAX_DESC_CHARS = 2000
OUT_DIR = Path(__file__).resolve().parent.parent / 'ml_artifacts'


def issue_text(title, description):
    """Must stay identical to services.ml_service.issue_text."""
    return f"{title or ''} {(description or '')[:MAX_DESC_CHARS]}".strip()


def load(root):
    frames = []
    for name, rel in PROJECTS.items():
        df = pd.read_csv(Path(root) / rel, low_memory=False)
        text = [issue_text(t, d) for t, d in zip(df['Summary'].fillna(''), df['Description'].fillna(''))]
        frames.append(pd.DataFrame({'text': text, 'y': df['Priority'].map(MAP), 'project': name}))
    return pd.concat(frames, ignore_index=True).dropna(subset=['y']).reset_index(drop=True)


def class_weights(y_idx, alpha, use_importance=True):
    counts = np.bincount(y_idx, minlength=len(LABELS)).astype(float)
    w = (counts.max() / counts) ** alpha
    if use_importance:
        w = w * np.array([S_IMPORTANCE[l] for l in LABELS])
    w = w * (len(y_idx) / (w * counts).sum())  # mean sample weight = 1, keeps C comparable across alphas
    return {i: float(w[i]) for i in range(len(LABELS))}


def make_pipeline(cw, C):
    return Pipeline([
        ('tfidf', TfidfVectorizer(ngram_range=(1, 2), sublinear_tf=True, stop_words='english',
                                  min_df=3, max_df=0.5, max_features=100000, strip_accents='unicode')),
        ('clf', LogisticRegression(max_iter=2000, C=C, class_weight=cw)),
    ])


def metrics(y, pred):
    p, r, f, _ = precision_recall_fscore_support(y, pred, labels=range(4), zero_division=0)
    return {
        'macro_f1': float(f1_score(y, pred, average='macro', labels=range(4), zero_division=0)),
        'accuracy': float(np.mean(y == pred)),
        'critical_precision': float(p[0]), 'critical_recall': float(r[0]), 'critical_f1': float(f[0]),
        'per_class_f1': {l: float(v) for l, v in zip(LABELS, f)},
        'per_class_recall': {l: float(v) for l, v in zip(LABELS, r)},
    }


def bootstrap_ci(y, pred, n=400, seed=0):
    rng = np.random.default_rng(seed)
    vals = []
    for _ in range(n):
        j = rng.integers(0, len(y), len(y))
        vals.append(f1_score(y[j], pred[j], average='macro', labels=range(4), zero_division=0))
    lo, hi = np.percentile(vals, [2.5, 97.5])
    return [float(lo), float(hi)]


def main(root):
    data = load(root)
    y = data['y'].map({l: i for i, l in enumerate(LABELS)}).values
    X = data['text'].values
    idx = np.arange(len(data))
    tr_i, rest = train_test_split(idx, test_size=0.4, random_state=SEED, stratify=y)
    va_i, te_i = train_test_split(rest, test_size=0.5, random_state=SEED, stratify=y[rest])
    print(f'rows={len(data)} train={len(tr_i)} val={len(va_i)} test={len(te_i)}')
    print('class share:', {l: round(float(np.mean(y == i)), 3) for i, l in enumerate(LABELS)})

    # ---- 1. model selection on validation only
    grid = []
    for a in ALPHAS:
        for C in C_GRID:
            m = make_pipeline(class_weights(y[tr_i], a), C).fit(X[tr_i], y[tr_i])
            v = metrics(y[va_i], m.predict(X[va_i]))
            grid.append({'alpha': a, 'C': C, 'val_macro_f1': v['macro_f1'], 'val_critical_recall': v['critical_recall']})
            print(f"  val  alpha={a:<4} C={C:<3} macroF1={v['macro_f1']:.3f} critR={v['critical_recall']:.3f} critP={v['critical_precision']:.3f}")
    best = max(grid, key=lambda g: g['val_macro_f1'])
    print('chosen on validation:', best)

    # ---- 2. refit on train+val, score the test split once (plus baselines for the report)
    trv = np.concatenate([tr_i, va_i])
    final = make_pipeline(class_weights(y[trv], best['alpha']), best['C']).fit(X[trv], y[trv])
    test = metrics(y[te_i], final.predict(X[te_i]))
    test['macro_f1_ci95'] = bootstrap_ci(y[te_i], final.predict(X[te_i]))
    print(f"TEST macroF1={test['macro_f1']:.3f} CI={test['macro_f1_ci95']} critR={test['critical_recall']:.3f} critP={test['critical_precision']:.3f}")

    baselines = {}
    for name, cw in [('E1_unweighted', None), ('E2_balanced', class_weights(y[trv], 1.0, use_importance=False))]:
        m = make_pipeline(cw, best['C']).fit(X[trv], y[trv])
        baselines[name] = metrics(y[te_i], m.predict(X[te_i]))
    major_only = metrics(y[te_i], np.full(len(te_i), LABELS.index('major')))
    baselines['majority_class'] = major_only

    # ---- 3. leave-one-project-out transfer check (same hyper-parameters)
    transfer = {}
    for held in PROJECTS:
        train_mask = (data['project'] != held).values
        test_mask = ~train_mask
        m = make_pipeline(class_weights(y[train_mask], best['alpha']), best['C']).fit(X[train_mask], y[train_mask])
        transfer[held] = metrics(y[test_mask], m.predict(X[test_mask]))
        print(f"  held-out {held:7s} macroF1={transfer[held]['macro_f1']:.3f} critR={transfer[held]['critical_recall']:.3f}")

    # ---- 4. ship the train+val model
    OUT_DIR.mkdir(exist_ok=True)
    meta = {
        'name': 'IntelliTrack severity model',
        'method': 'TF-IDF (word 1-2 grams) + logistic regression, severity-aware class weights',
        'weights': {'alpha': best['alpha'], 'C': best['C'], 'importance': S_IMPORTANCE,
                    'formula': 'W_c = (N_max/N_c)^alpha * S_c, normalised to mean 1'},
        'labels': LABELS,
        'data': 'GitBugs Hadoop+HBase+Spark (Patil 2025, CC BY 4.0, arXiv:2504.09651); Jira priority as severity proxy',
        'split': '60/20/20 stratified, seed 42; alpha and C chosen on validation; test scored once',
        'n_train_final': int(len(trv)), 'n_test': int(len(te_i)),
        'sklearn': sklearn.__version__, 'trained_on_date': date.today().isoformat(),
        'test': test,
    }
    joblib.dump({'pipeline': final, 'labels': LABELS, 'metadata': meta}, OUT_DIR / 'severity_model.joblib', compress=3)
    report = {'grid_validation': grid, 'chosen': best, 'test': test, 'baselines_test': baselines,
              'leave_one_project_out': transfer, 'metadata': meta}
    (OUT_DIR / 'severity_metrics.json').write_text(json.dumps(report, indent=2))
    print('saved', OUT_DIR / 'severity_model.joblib', f"({(OUT_DIR / 'severity_model.joblib').stat().st_size / 1e6:.1f} MB)")


if __name__ == '__main__':
    main(sys.argv[1])
