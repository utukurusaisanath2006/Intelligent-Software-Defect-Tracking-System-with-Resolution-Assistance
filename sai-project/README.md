# IntelliTrack — Intelligent Software Defect Tracking System with Resolution Assistance

IntelliTrack is a Flask defect tracker where reporters describe a bug in plain words and a machine-learning layer does the triage: it classifies severity and priority, compares the report with every other ticket, scores the risk, and assigns it to the developer best placed to fix it.

Beyond defect tracking, IntelliTrack provides role-based dashboards, sprint management, issue lifecycle tracking, collaboration tools, and resolution assistance to streamline the software development and quality assurance process.

## Application Experience & User Journey

When users access IntelliTrack, they are welcomed by an intuitive and visually engaging landing page that introduces the platform and its purpose. From there, visitors can explore the Home and About Us sections or proceed to the Login page to access the application.

Upon successful authentication, users are seamlessly redirected to their respective role-based dashboards — Admin, Developer, Reporter, and QA. Each dashboard provides a dedicated workspace with relevant functionalities, enabling users to manage issues, track progress, collaborate with team members, and perform operations according to their assigned responsibilities.

## Application Navigation Flow:

                 IntelliTrack
                 Welcome Page
                       |
            +----------+----------+
            |          |          |
            v          v          v
           Home     About Us    Login
                                  |
                                  v
                          Authentication
                                  |
                                  v
                          Role Identification
                                  |
                 +----------------+----------------+
                 |                |                |
                 v                v                v
               Admin          Developer         Reporter/QA
             Dashboard        Dashboard          Dashboard

---

## System Architecture

For a detailed overview of the Frontend, Backend, Database,
Machine Learning, Security, and DevOps architecture, see
[System Architecture](docs/SYSTEM_ARCHITECTURE.md ).

## Highlights


- **ML triage**: severity from a model trained on 28,181 real Apache Jira issues; priority from severity issue type. Reporters never pick severity, priority or an assignee.

- **Workload-aware auto-assignment**: every new issue goes to the developer with the best mix of free capacity and relevant past work.

- **ML Risk Analysis panel**: an animated, step-by-step analysis on every issue, ending in a 0–100 risk verdict with its reasons.

- **Duplicate detection**: TF-IDF similarity search that surfaces likely duplicates and their root causes.

- **Hand-over control**: developers request transfers to each other; admins can force-assign and lock work to a developer.

- **Role-specific workspaces & profiles**: dedicated Developer Dashboard (`/developer/dashboard`) with filterable queue, priority queue, SLA aging alerts, and unassigned issues; User Profile page (`/profile/`) to manage personal details, passwords, 2FA, and notification preferences.

- **Collaboration & Sprint Kanban**: drag-and-drop Sprint Kanban board, `@username` mentions in comments, and CSV bulk issue import with auto-classification.
- **Issue collaboration & recovery**: project-scoped labels, duplicate/blocker/related issue links, issue watchers with notifications, sprint burndown snapshots, and an admin-only trash with restore.

- **Advanced dashboard analytics**: Admin analytics dashboard with KPI cards, issue status and severity distribution, category breakdown, issue trends, and project/developer performance insights.

- **Issue lifecycle visualization**: Compares daily reported and resolved issues over a selectable date range, helping administrators understand issue inflow and resolution trends.

- **ML feedback tracking**: Records the ML vs. human severity agreement rate in `/admin/analytics`.

- **REST API Architecture**: Dedicated REST API endpoints for issue management, sprint operations, comments, assignment, and other core application workflows, implemented through backend route modules.

- **Unified Issue Activity Timeline API**: A centralized API ("GET /issues/<issue_key>/timeline") that retrieves chronological issue activities, including issue creation, assignment, reassignment, status transitions, and comments. Documentation: `docs/API_V1_ISSUE_TIMELINE.md`.

- **API Testing & Validation**: Automated Pytest coverage for API endpoints, request validation, workflow operations, and error handling, maintained in the `tests/` directory.

- **API Documentation**: Structured REST API documentation covering endpoint details, request parameters, response formats, and usage examples, maintained in the `docs/` directory.



### Roles:

**Admin** (users, projects, analytics, force-assign),
**Developer** (work queue, risk analysis, investigation notes, transfers),
**Reporter / QA** (report issues, verify fixes).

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
| Ticket comparison | `services/ml_service.py` | TF-IDF (1–2 grams) fitted per project and cached until its issues change. Cosine scores ≥ 0.15 are flagged as likely duplicates. Suggestions (cosine ≥ 0.08) are ordered by a small re-ranking model (`services/duplicate_ranker.py`, trained with `ml/train_ranker.py`): on 254 held-out GitBugs pairs the known duplicate is in the top 5 for 70%, against 53% for the previous order and 0.15 cut-off. |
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

## Backend Architecture

text
                 IntelliTrack Backend Architecture
                              |
                              v
                  Frontend / User Interface
             (Flask Templates, HTML, CSS, JavaScript)
                              |
                              v
                    Flask Application Layer
                 (Application Entry Point: app.py)
                              |
                              v
                     Routing & REST APIs
             (Issue, Sprint, User, Project, Timeline)
                              |
                              v
                  Validation & Authorization
             (Input Validation, Authentication,
                  Role-Based Access Control)
                              |
                              v
                    Business Logic Layer
          +-------------------+-------------------+
          |                   |                   |
          v                   v                   v
     Issue Service      Sprint Service      Assignment
     & Workflow         & Management         & Notifications
          |                   |                   |
          +-------------------+-------------------+
                              |
                              v
                      Activity Management
                  (Timeline, Comments, Audit Logs)
                              |
                              v
                    Data Access / ORM Layer
                       (SQLAlchemy Models)
                              |
                              v
                       Database Layer
          (Users, Projects, Issues, Sprints, Comments,
                   Activities, Notifications)
                              |
                              v
                     SQLite Database
                  (instance/intellitrack.db)



| Backend Stage | Module / File | What it does |
|---|---|---|
| Application | app.py | Initializes the Flask application and registers application components. |
| Routing | routes/ | Handles application routes and REST API requests. |
| Sprint Management | routes/sprints.py | Manages sprint operations and sprint-related endpoints. |
| Data Models | models/ | Defines database entities and relationships using SQLAlchemy. |
| Sprint Model | models/sprint.py | Defines sprint data structure and database relationships. |
| Business Logic | services/ | Contains reusable business logic for application operations. |
| Assignment | services/assignment_service.py | Handles workload-aware developer assignment. |
| Risk Analysis | services/risk_service.py | Calculates issue risk and provides risk analysis. |
| Analytics | services/analytics_service.py | Provides backend analytics and dashboard data. |
| Issue Timeline API | docs/API_V1_ISSUE_TIMELINE.md | Documents the unified issue activity timeline API. |
| Testing | tests/ | Contains automated backend and API tests using Pytest. |



## Technology Stack

- **Backend**: Python 3.11+, Flask, Flask-SQLAlchemy, Flask-Login, Flask-WTF, Alembic, SQLite (PostgreSQL via `DATABASE_URL`)
- **ML**: scikit-learn (TF-IDF, logistic regression, cosine similarity), joblib
- **Frontend**: Jinja2, HTML5, CSS3 design tokens, vanilla JavaScript, Chart.js
- **Testing**: Pytest with an in-memory SQLite database

---


## Run Locally (Windows PowerShell)

Requires **Python 3.11 or newer**. Python 3.10 fails at `pip install` because `scikit-learn==1.9.1` has no build for it, and the app then stops with `No module named 'sklearn'`. Check with `python --version`; on a machine with several Pythons, create the environment with `py -3.11 -m venv .venv`.

The database file is not in Git. `flask init-db` creates the tables and `flask seed-db` loads the demo data. If you skip them, login fails with `OperationalError: no such table`. If your migrations are current, `flask db upgrade` does the same job as `flask init-db`.

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
Copy-Item .env.example .env
$env:FLASK_APP = "app.py"
flask db upgrade
flask seed-db
python app.py
```

Open **http://127.0.0.1:5000**. Set a strong `SECRET_KEY` in `.env`, and use a WSGI server (Waitress or Gunicorn) behind HTTPS in production.

### Team accounts (seeded)

| Role | Email | Password |
| :--- | :--- | :--- |
| **Admin** | `hanvith.admin@intellitrack.dev` (Hanvith Varma) | `admin123` |
| **Developer** | `hanvith@intellitrack.dev` (Hanvith Varma) | `dev123` |
| **Developer** | `aathilakshmi@intellitrack.dev` (Aathi Laxmi) | `dev123` |
| **Developer** | `deepanshu@intellitrack.dev` (Deepanshu Upadhyay) | `dev123` |
| **Reporter / QA** | `saisanath@intellitrack.dev` (Saisanath) | `reporter123` |
| **Reporter / QA** | `lahari@intellitrack.dev` (Lahari Bhairi) | `reporter123` |

These six are the only accounts (Hanvith has two: the admin and his developer account). `flask seed-db` merges the older demo accounts in the shipped database (`admin@`, `akash@`, `aakash@`, `laxmiji@intellitrack.dev`, `lahari@intellitrack.user`) into them, keeping their issues and history. An old account that appears in the audit log is retired (hidden, no sign-in) rather than deleted, because that log is append-only.

The following predefined accounts are seeded into the IntelliTrack database for demonstration and evaluation purposes. They allow reviewers and developers to explore the application through different role-based workspaces.

Passwords are stored only as scrypt hashes; override them with `SEED_ADMIN_PASSWORD`, `SEED_DEV_PASSWORD` and `SEED_REPORTER_PASSWORD`.


### Email

Emails are suppressed by default (`MAIL_SUPPRESS_SEND=true`). To send real email, set `MAIL_SUPPRESS_SEND=false` and either `SENDGRID_API_KEY` (Twilio SendGrid API; `MAIL_DEFAULT_SENDER` must be a sender verified in SendGrid) or the `MAIL_SERVER` SMTP settings. Keep keys in the environment, never in Git.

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

## Acknowledgements

IntelliTrack represents the practical application of concepts and skills acquired throughout the project development process. The project provided an opportunity to work with real-world software development practices, including requirement analysis, system design, collaborative development, version control, database integration, and software testing.

The development process also involved continuous refinement, integration of individual contributions, and validation of the application to maintain consistency, usability, and reliability.
