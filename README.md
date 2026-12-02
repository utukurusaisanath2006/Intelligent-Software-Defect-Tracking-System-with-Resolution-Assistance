# IntelliTrack — Intelligent Software Defect Tracking System with Resolution Assistance

IntelliTrack is a full-stack web application built with **Python 3 / Flask** and **Vanilla HTML5 / CSS3 / ES6+ JavaScript** that centralizes software defect reporting, deterministic classification, prioritization, workflow lifecycle management, collaboration, sprint planning, and quality analytics.

---

## Key Features

- **Role-Based Workspaces & Access Control (RBAC)**
  - **Admin**: System overview, user & role administration (with last-admin protection), project lifecycle & archiving, sprint planning, analytics charts, CSV export, audit logs, and system configuration.
  - **Developer**: Focused work queue, assigned/in-progress/critical metrics, investigation notes (root cause & resolution), workflow state transitions, ML risk analysis, and transfer requests to other developers.
  - **Reporter / QA**: Plain-language issue reporting (severity, priority and assignee are set automatically) with file attachments, awaiting-verification tracking, collaborative commenting, and fix verification / reopening.
- **Centralized Workflow Engine**
  - Server-enforced lifecycle transitions: `Reported → Triaging → Assigned → In Progress → Code Review → QA Verification → Resolved → Closed` (with `Reopened` and QA return paths).
  - Atomic database commits recording issue state updates, chronological audit trail entries (`Activity`), and in-app `Notification` records together.
- **ML Triage, Risk Analysis & Auto-Assignment** (see [ML Architecture](#ml-architecture))
  - Reporters only describe the problem; severity and priority are classified by a trained text model plus escalation rules.
  - New issues are auto-assigned to the best-fit developer by workload and past-work similarity.
  - Animated **ML Risk Analysis** panel on every issue: severity probabilities, escalation indicators, comparison with other tickets, team workload, and a 0–100 risk verdict.
  - Developer-to-developer **transfer requests** and admin **force-assign with lock**.
  - Context-aware debugging checklists and duplicate/related issue detection (TF-IDF similarity).
- **Analytics & Reporting**
  - Real-time database-backed metrics: status/severity/category distributions, 30-day defect trends, average & median resolution times, backlog health score, developer workload, and project comparisons.
  - Chart.js visualizations styled to match the design system plus one-click CSV report export.
- **Sprint Planning**
  - Sprint creation, status progression (`Planning → Active → Completed`), project backlog assignment, and live completion metrics.
- **Swiss Grid × Industrial Instrument UI**
  - Warm off-white (`#F4F1E9` / `#FBFAF6`) editorial palette, signal orange (`#E76F32`) accents, semantic status badges with text labels, monospaced technical identifiers, responsive mobile drawer, and reduced-motion support.

---

## Technology Stack

- **Backend**: Python 3.11+, Flask, Flask-SQLAlchemy, Flask-Login, Flask-WTF (CSRF), Werkzeug password hashing, SQLite (PostgreSQL-compatible via `DATABASE_URL`)
- **Frontend**: HTML5, CSS3 (custom design tokens, zero CSS frameworks), Vanilla ES6+ JavaScript, Jinja2 templates, Chart.js 4, inline SVGs
- **ML / NLP**: scikit-learn (TF-IDF, logistic regression, cosine similarity), joblib model artifact
- **Testing**: Pytest + Flask test client with isolated in-memory SQLite database

---

## Architecture & Directory Structure

```text
Browser → Flask Routes & REST API (/api/v1) → Business Services → SQLAlchemy Models → SQLite / PostgreSQL
```

```text
Info-B5-G3-ISDTS-/
├── app.py                     # Flask app factory, CLI commands, error handlers, security headers
├── config.py                  # Development, Testing, and Production config classes
├── extensions.py              # SQLAlchemy, LoginManager, and CSRFProtect instances
├── seed.py                    # Repeatable demo data seeder
├── requirements.txt           # Python dependencies
├── .env.example               # Environment configuration template
├── models/
│   ├── __init__.py
│   ├── user.py                # User model with password hashing & RBAC helpers
│   ├── project.py             # Project & ProjectMembership models
│   ├── issue.py               # Core Issue model with lifecycle & metadata
│   ├── comment.py             # Issue discussion comments
│   ├── activity.py            # Chronological audit log
│   ├── attachment.py          # File attachment metadata
│   ├── sprint.py              # Agile sprints
│   ├── release.py             # Software releases / milestones
│   ├── notification.py        # In-app user notifications
│   └── assignment.py          # Assignment locks & transfer requests
├── services/
│   ├── workflow_service.py    # Centralized state machine & role transition rules
│   ├── issue_service.py       # Issue CRUD, filtering, pagination, duplicate search
│   ├── classification_service.py # Explainable keyword/matrix categorization & priority
│   ├── resolution_assistant.py   # Debugging checklists & related issue suggestions
│   ├── analytics_service.py   # Database-backed quality metrics & workload queries
│   ├── ml_service.py          # TF-IDF similarity retrieval + ML severity model (rule fallback)
│   ├── assignment_service.py  # Workload-aware auto-assignment
│   ├── risk_service.py        # ML risk analysis for the issue page
│   ├── transfer_service.py    # Transfer requests & admin assignment locks
│   └── notification_service.py   # In-app notification dispatch & read tracking
├── routes/
│   ├── __init__.py
│   ├── auth.py                # Login, registration, logout
│   ├── dashboard.py           # Role-aware dashboard routing
│   ├── issues.py              # Issue list, create, detail, comments, transitions, uploads
│   ├── projects.py            # Project list & detail views
│   ├── sprints.py             # Sprint list, detail, creation, backlog assignment
│   ├── admin.py               # User/project admin, analytics, CSV export, audit log, settings
│   └── api.py                 # JSON REST API (/api/v1/...)
├── templates/
│   ├── base.html              # Shared authenticated shell (sidebar, topbar, search, notifications)
│   ├── base_unauth.html       # Minimal shell for auth & error pages
│   ├── auth/                  # login.html, register.html
│   ├── dashboards/            # reporter.html, developer.html
│   ├── issues/                # list.html, create.html, detail.html
│   ├── projects/              # list.html, detail.html
│   ├── sprints/               # list.html, detail.html
│   ├── admin/                 # overview, users, user_form, projects, project_form, analytics, activity, settings
│   ├── components/            # pagination.html, empty_state.html
│   └── errors/                # 403.html, 404.html, 500.html
├── static/
│   ├── css/                   # tokens.css, layout.css, components.css, glow.css, risk.css
│   ├── js/                    # app.js, issues.js, dashboard.js, risk.js
│   └── uploads/               # Uploaded issue attachments
└── tests/
    ├── conftest.py
    ├── test_auth.py
    ├── test_issues.py
    ├── test_workflow.py
    ├── test_permissions.py
    ├── test_api.py
    ├── test_ml.py             # ML severity model & similarity
    ├── test_assignment.py     # Auto-triage & workload-aware assignment
    ├── test_transfers.py      # Transfer requests & admin locks
    └── test_risk.py           # Risk analysis scoring & panel
ml/                            # Training & evaluation scripts
ml_artifacts/                  # Trained severity model + metrics
migrations/versions/           # Alembic migrations (incl. assignment locks & transfers)
```

---

## Local Setup & Execution (Windows PowerShell)

### 1. Create and Activate Virtual Environment

Requires **Python 3.11 or newer** (scikit-learn 1.9.1).

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
```

### 2. Install Dependencies

```powershell
pip install -r requirements.txt
```

### 3. Configure Environment Variables

```powershell
Copy-Item .env.example .env
```

Edit `.env` to set a strong `SECRET_KEY` (and optional PostgreSQL `DATABASE_URL` when deploying beyond SQLite).

### 4. Initialize and Seed Database

```powershell
$env:FLASK_APP = "app.py"
flask init-db
flask seed-db
```

### 5. Run the Application Locally

```powershell
python app.py
```

Open **http://127.0.0.1:5000** in your browser.

> **Production Note**: Do not use Flask's built-in development server in production. Use a WSGI server such as **Waitress** (Windows) or **Gunicorn** (Linux) behind a reverse proxy with HTTPS enabled.

---

## Demo Development Accounts

After running `flask seed-db`, the following local development accounts are available. All account credentials in `seed.py` are securely pre-hashed using industry-standard Werkzeug scrypt hashing—no raw plaintext passwords are ever hardcoded in the codebase:

| Role | Email | Password |
| :--- | :--- | :--- |
| **Admin** | `saisanath@intellitrack.dev` (Saisanath) | `admin123` |
| **Developer** | `hanvith@intellitrack.dev` (Hanvith Varma) | `dev123` |
| **Developer** | `aathilakshmi@intellitrack.dev` (Aathilakshmi) | `dev123` |
| **Developer** | `deepanshu@intellitrack.dev` (Deepanshu) | `dev123` |
| **Reporter / QA** | `lahari@intellitrack.dev` (Lahari) | `reporter123` |
| **Reporter / QA** | `aakash@intellitrack.dev` (Aakash) | `reporter123` |

> **Security Note**: In compliance with secure coding standards, passwords are never hardcoded as plaintext in source code or the database. In `seed.py`, user records use pre-computed cryptographic password hashes. You can also customize seed passwords dynamically via the `SEED_ADMIN_PASSWORD`, `SEED_DEV_PASSWORD`, and `SEED_REPORTER_PASSWORD` environment variables.

---

## ML Architecture

IntelliTrack's ML layer turns a plain-language bug report into a classified, risk-scored, owned ticket, with no manual triage. It is built on the trained models in `ml_artifacts/` (details in the next section) and falls back to rules whenever ML is unavailable.

```text
Reporter describes the problem (title + description only)
        │
        ▼
┌──────────────────────────── ML triage pipeline ────────────────────────────┐
│ 1. Text model          TF-IDF + logistic regression  → severity probabilities │
│ 2. Escalation rules    critical indicators (crash, production, outage…)       │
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
| Severity & priority | `services/ml_service.py`, `services/classification_service.py` | Trained severity classifier; explicit critical indicators escalate to critical; priority from the severity × type matrix. Reporters cannot set severity or priority; the server always classifies them. |
| Ticket comparison | `services/ml_service.py` (`find_similar`, `similarity_scores`) | TF-IDF (1–2 grams) fitted per project, cached until the project's issues change. Scores ≥ 0.15 are flagged as likely duplicates. |
| Auto-assignment | `services/assignment_service.py` | Ranks active project developers. **Workload** = Σ severity weight (critical 5, major 3, minor 2, trivial 1) × status share (assigned/in progress/reopened 1.0, code review 0.6, QA 0.3). **Expertise** = best TF-IDF similarity between the new issue and the developer's past issues (falls back to same-category history without ML). Fit = 0.55·expertise + 0.45·availability, shifting to 0.35/0.65 for critical issues so they reach someone free fast. Switch off with `AUTO_ASSIGN=false`. |
| Risk analysis | `services/risk_service.py`, `static/js/risk.js` | Packages the stages above for the issue page. Risk score = 100 × Σ p(severity) × weight (critical 1.0, major 0.66, minor 0.33, trivial 0); a critical indicator sets a floor of 80. Levels: ≥75 critical, ≥50 high, ≥25 moderate, else low. The panel replays the analysis step by step; every number shown is computed server-side. |
| Hand-over control | `services/transfer_service.py`, `models/assignment.py` | Developers request transfers (reason required) that move only when the target accepts; admins can force-assign and **lock** an issue so it cannot be transferred. Every step is logged in the activity timeline and notified. |

All ML features degrade gracefully: with `USE_ML=false`, a missing model file or a missing scikit-learn, severity comes from the rule engine, similarity from keyword matching, and assignment expertise from category history.

---

## NLP / Machine Learning Layer

Implemented in `services/ml_service.py` and used by `ClassificationService` (severity) and `IssueService.get_similar_issues` (duplicates / related issues). Every feature falls back to the original rules when scikit-learn or `ml_artifacts/severity_model.joblib` is missing, when loading fails, or when `USE_ML=false`.

| Feature | Method | Where it shows up |
| :--- | :--- | :--- |
| Similar / duplicate issues | TF-IDF (word 1-2 grams) + cosine similarity, fitted per project, cached until the project's issues change | Issue detail page and `/api/v1/issues/<key>/suggestions` (each match has a `similarity` score and its root cause) |
| Severity suggestion | TF-IDF + logistic regression with **severity-aware class weights** (below); an explicit critical keyword still escalates to critical | Create-issue preview, issue detail, `/api/v1/classify` (`severity_source` is `ml`, `rules_escalation` or `rules`) |

Category stays rule-based (no labelled category data was available). Priority still comes from the severity x type matrix.

### Handling class imbalance

Severity is heavily skewed (major 74%, minor 21%, critical 3%, trivial 2%). Each class gets the weight

`W_c = (N_max / N_c)^alpha x S_c`

where `alpha` controls how much rarity counts and `S_c` is how costly a mistake on that class is (critical 2.0, major 1.5, minor 1.0, trivial 0.5). Weights are normalised to mean 1. `alpha` and `C` were chosen on a validation split only; the shipped model is refitted on train + validation and scored once on the untouched test split.

### Measured results

Data: [GitBugs](https://github.com/av9ash/gitbugs) (Patil 2025, CC BY 4.0, arXiv:2504.09651), Hadoop + HBase + Spark, 28,181 issues. Jira priority is used as a **proxy** label for severity (Blocker/Critical to critical, Major to major, Minor to minor, Trivial to trivial). 60/20/20 stratified split, seed 42, 5,637 test issues.

| Model (test split) | Macro-F1 | Accuracy | Critical recall | Critical precision |
| :--- | :--- | :--- | :--- | :--- |
| Always predict "major" | 0.212 | 0.739 | 0.000 | 0.000 |
| Original rule engine (real `ClassificationService`, same test split) | 0.227 | 0.362 | 0.112 | 0.110 |
| Plain logistic regression | 0.279 | 0.753 | 0.006 | 0.500 |
| Balanced class weights | 0.401 | 0.641 | 0.385 | 0.177 |
| **Severity-aware weights (shipped, alpha = 1.0, C = 1)** | **0.395** (95% CI 0.374-0.418) | 0.684 | **0.425** | 0.156 |
| Shipped end to end (model + critical-keyword escalation, same test split) | 0.385 (95% CI 0.366-0.407) | 0.669 | 0.447 | 0.132 |

Per-class F1 of the shipped model: critical 0.23, major 0.81, minor 0.40, trivial 0.14. The old rule engine scored macro-F1 0.227 on the same 5,637 held-out issues (paired gain +0.157, 95% CI 0.133-0.181). Severity-aware and balanced weighting are statistically tied on macro-F1; the shipped choice finds more critical bugs and has better accuracy.

Critical-keyword escalation was kept after checking it on validation data: macro-F1 0.383 vs 0.385 without it, critical recall 0.397 vs 0.341.

Duplicate retrieval, 1,021 known duplicate pairs (Hadoop, HBase, Spark, Cassandra): the known duplicate is in the top 5 results **51.9%** of the time (top-1 34.5%, top-10 58.6%), against **0.8%** for the previous keyword matcher.

### Limits you should know about

- Severity labels are a proxy (Jira priority), so the model learns "what developers prioritise", not impact. Critical (F1 0.23) and trivial (0.14) remain hard.
- Trained on open-source infrastructure projects. When trained on two projects and tested on the third, macro-F1 falls to 0.28-0.34 (hadoop 0.344, hbase 0.335, spark 0.284), so expect weaker results on domains such as banking or e-commerce.
- Scores are not calibrated probabilities; the UI says "score" and always shows the result as a suggestion that a human accepts or dismisses.
- Similar-issue search uses a minimum cosine score of 0.15. Unrelated issues return nothing, which is intended (the seeded demo issues are deliberately unrelated).

### Retrain and re-evaluate

```powershell
git clone https://github.com/av9ash/gitbugs.git ..\gitbugs
pip install -r ml\requirements-train.txt
python ml\train_severity.py ..\gitbugs       # tunes on validation, scores test once, writes ml_artifacts\severity_model.joblib and severity_metrics.json
python ml\evaluate_retrieval.py ..\gitbugs   # writes ml_artifacts\retrieval_metrics.json
```

The model file must be loaded with the scikit-learn version it was trained with (`requirements.txt` pins it).

### Demo

1. Log in as `lahari@intellitrack.dev` (reporter) and report *"Payment page crashes and customers cannot complete checkout"* ("The checkout API returns a 500 error in production for all users") in E-Commerce Platform. No severity or priority is asked for.
2. It is saved as **Critical / Urgent** and auto-assigned to the developer with the most free capacity (Deepanshu in the seed data); the timeline explains why.
3. Log in as `deepanshu@intellitrack.dev` and open the issue: the **ML Risk Analysis** panel runs (≈ 80/100, critical risk).
4. Duplicate check: report *"Stock count goes negative when many shoppers checkout at once"*; ECOM-1 appears as a similar issue with its root cause.

---

## Running Automated Tests

```powershell
python -m pytest -v
```

The comprehensive test suite (121 tests, including 42 for the ML layer, auto-assignment, transfers and risk analysis) runs against an isolated in-memory SQLite database (`TestingConfig`) and verifies authentication, RBAC, project-level authorization (IDOR protection), issue CRUD, attachments, workflow state enforcement, classification, resolution suggestions, REST API responses, analytics queries, CSV export, and enterprise security hardening.
