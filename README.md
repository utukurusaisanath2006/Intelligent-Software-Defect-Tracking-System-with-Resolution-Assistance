# IntelliTrack — Intelligent Software Defect Tracking System with Resolution Assistance

This Project Is made with the help of AI.

IntelliTrack is a Flask defect tracker where reporters describe a bug in plain words and a machine-learning layer does the triage: it classifies severity and priority, compares the report with every other ticket, scores the risk, and assigns it to the developer best placed to fix it.

---

## Highlights

- **ML triage**: severity from a model trained on 28,181 real Apache Jira issues; priority from severity × issue type. Reporters never pick severity, priority or an assignee.
- **Workload-aware auto-assignment**: every new issue goes to the developer with the best mix of free capacity and relevant past work.
- **ML Risk Analysis panel**: an animated, step-by-step analysis on every issue, ending in a 0–100 risk verdict with its reasons.
- **Duplicate detection**: TF-IDF similarity search that surfaces likely duplicates and their root causes.
- **Hand-over control**: developers request transfers to each other; admins can force-assign and lock work to a developer.
- **Role-specific workspaces & profiles**: dedicated Developer Dashboard (`/developer/dashboard`) with filterable queue, priority queue, SLA aging alerts, and unassigned issues; User Profile page (`/profile/`) to manage personal details, passwords, 2FA, and notification preferences.
- **Collaboration & Sprint Kanban**: drag-and-drop Sprint Kanban board, `@username` mentions in comments, and CSV bulk issue import with auto-classification.
- **Advanced dashboard analytics**: Admin analytics dashboard with KPI cards, issue status and severity distribution, category breakdown, issue trends, and project/developer performance insights.
- **Issue lifecycle visualization**: Compares daily reported and resolved issues over a selectable date range, helping administrators understand issue inflow and resolution trends.
- **ML feedback tracking**: Records the ML vs. human severity agreement rate in `/admin/analytics`.

Roles: **Admin** (users, projects, analytics, force-assign), **Developer** (work queue, risk analysis, investigation notes, transfers), **Reporter / QA** (report issues, verify fixes).

---

## ML Architecture

```text
Reporter describes the problem (title + description only)
        │
        ▼
┌──────────────────────────── ML triage pipeline ────────────────────────────┐
│ 1. Text model          TF-IDF + logistic regression  → severity probabilities │
│ 2. Escalation          critical indicators (crash, production, outage…)       │
│ 3. Priority matrix     severity × issue type          → priority              │
│ 4. Similarity search   TF-IDF cosine vs. project tickets → duplicates/nearest │
│ 5. Workload model      open work weighted by severity & status                │
│ 6. Auto-assignment     fit = expertise (past-work similarity) + availability  │
│ 7. Risk verdict        0–100 risk score + level + reasons                     │
└─────────────────────────────────────────────────────────────────────────────┘
        │
        ▼
Developer queue (severity/priority set) → ML Risk Analysis panel → transfer / lock controls
```

| Stage | Module | What it does |
| :--- | :--- | :--- |
| Severity & priority | `services/ml_service.py`, `services/classification_service.py` | Trained severity classifier; explicit critical indicators escalate to critical; priority from the severity × type matrix. The server always classifies; reporters cannot override it. |
| Ticket comparison | `services/ml_service.py` | TF-IDF (1–2 grams) fitted per project and cached until its issues change. Cosine scores ≥ 0.15 are flagged as likely duplicates. |
| Auto-assignment | `services/assignment_service.py` | **Workload** = Σ severity weight (critical 5, major 3, minor 2, trivial 1) × status share (assigned/in progress/reopened 1.0, code review 0.6, QA 0.3). **Expertise** = best similarity between the new issue and the developer's past issues. Fit = 0.55·expertise + 0.45·availability, shifting to 0.35/0.65 for critical issues so they reach someone free fast. |
| Risk analysis | `services/risk_service.py`, `static/js/risk.js` | Risk = 100 × Σ p(severity) × weight (critical 1.0, major 0.66, minor 0.33, trivial 0); a critical indicator sets a floor of 80. Levels: ≥75 critical, ≥50 high, ≥25 moderate, else low. Every number shown is computed server-side. |
| Hand-over control | `services/transfer_service.py`, `models/assignment.py` | Transfers need a reason and move only when the target accepts. Admin force-assign **locks** the issue so it cannot be transferred. Every step is logged and notified. |

### The severity model

Trained on [GitBugs](https://github.com/av9ash/gitbugs) (Patil 2025, CC BY 4.0, arXiv:2504.09651): Hadoop, HBase and Spark, 28,181 issues, 60/20/20 stratified split. Severity is heavily imbalanced (major 74%, critical 3%), so each class is weighted by rarity and by how costly a mistake on it is (critical highest).

| Held-out test set (5,637 issues) | Result |
| :--- | :--- |
| Macro-F1 | **0.395** (95% CI 0.374–0.418) |
| Accuracy | 0.684 |
| Critical recall | 0.425 |
| Duplicate retrieval (1,021 known pairs): known duplicate in top 5 | **51.9%** |

Retrain and re-evaluate:

```powershell
git clone https://github.com/av9ash/gitbugs.git ..\gitbugs
pip install -r ml\requirements-train.txt
python ml\train_severity.py ..\gitbugs
python ml\evaluate_retrieval.py ..\gitbugs
```

---

## Technology Stack

- **Backend**: Python 3.11+, Flask, Flask-SQLAlchemy, Flask-Login, Flask-WTF, Alembic, SQLite (PostgreSQL via `DATABASE_URL`)
- **ML**: scikit-learn (TF-IDF, logistic regression, cosine similarity), joblib
- **Frontend**: Jinja2, HTML5, CSS3 design tokens, vanilla JavaScript, Chart.js
- **Testing**: Pytest with an in-memory SQLite database

---

## Run Locally (Windows PowerShell)

Requires **Python 3.11 or newer**.

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
Copy-Item .env.example .env
$env:FLASK_APP = "app.py"
flask init-db
flask seed-db
python app.py
```

Open **http://127.0.0.1:5000**. Set a strong `SECRET_KEY` in `.env`, and use a WSGI server (Waitress or Gunicorn) behind HTTPS in production.

### Team accounts (seeded)

| Role | Email | Password |
| :--- | :--- | :--- |
| **Admin** | `saisanath@intellitrack.dev` (Saisanath) | `admin123` |
| **Developer** | `hanvith@intellitrack.dev` (Hanvith Varma) | `dev123` |
| **Developer** | `aathilakshmi@intellitrack.dev` (Aathi Laxmi) | `dev123` |
| **Developer** | `deepanshu@intellitrack.dev` (Deepanshu Upadhyay) | `dev123` |
| **Reporter / QA** | `lahari@intellitrack.dev` (Lahari Bhairi) | `reporter123` |
| **Reporter / QA** | `aakash@intellitrack.dev` (Aakash) | `reporter123` |

These six are the only accounts. `flask seed-db` merges the older demo accounts in the shipped database (`admin@`, `akash@`, `laxmiji@intellitrack.dev`, `lahari@intellitrack.user`) into them, keeping their issues and history. An old account that appears in the audit log is retired (hidden, no sign-in) rather than deleted, because that log is append-only.

Passwords are stored only as scrypt hashes; override them with `SEED_ADMIN_PASSWORD`, `SEED_DEV_PASSWORD` and `SEED_REPORTER_PASSWORD`.

### Demo

1. Sign in as Lahari and report *"Payment page crashes and customers cannot complete checkout"* in E-Commerce Platform. No severity or priority is asked for.
2. It is saved as **Critical / Urgent** and auto-assigned to the developer with the most free capacity; the timeline explains why.
3. Sign in as that developer and open the issue: the **ML Risk Analysis** panel runs and ends in a critical-risk verdict.
4. As a developer, request a transfer on another issue; as Saisanath, force-assign and lock one.

---

## API reference

[docs/API_REFERENCE.md](docs/API_REFERENCE.md) is generated from the code. After adding or changing
an `/api/v1` route, give it a docstring and run:

```powershell
python scripts/generate_api_docs.py
```

The tests fail if the file is out of date or a route has no description.

## Tests

```powershell
python -m pytest -q
```

160 tests cover authentication, 2FA, CSRF, RBAC and IDOR protection, workflow rules, uploads, profile & notification preferences, Sprint Kanban transitions, SLA aging, `@mentions`, CSV import, the REST API, analytics, and the ML layer (severity model, similarity, auto-assignment, transfers and risk analysis). Set `ENFORCE_ADMIN_2FA=false` if you want to skip mandatory Admin 2FA setup during local demos.
