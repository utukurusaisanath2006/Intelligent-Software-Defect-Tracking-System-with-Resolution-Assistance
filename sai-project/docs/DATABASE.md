# Database and Issue Collaboration

The database layer uses SQLAlchemy with SQLite by default and supports PostgreSQL
through `DATABASE_URL`. Apply schema changes with Flask-Migrate:

```powershell
flask db upgrade
```

The latest migration merges the TOTP encryption and issue-collaboration migration
branches. It adds project labels, issue links, issue watchers, daily sprint
snapshots, and the nullable `issues.deleted_at` column. Existing issue rows are
preserved.

## New features

| Feature | Storage | Behavior |
|---|---|---|
| Project labels | `labels`, `issue_labels` | Project members can add or remove colored labels on issues. Labels can be reused within their project. |
| Issue links | `issue_links` | Project members can relate issues as duplicates, blockers, or related work. Links cannot point to the same issue. |
| Issue watchers | `issue_watchers` | Project members can follow issues and receive status-change and comment notifications according to their notification preferences. |
| Sprint burndown | `sprint_snapshots` | Sprint pages record the day's issue totals and display saved open-issue counts against an ideal line. |
| Soft delete | `issues.deleted_at` | Administrators can move issues to Trash and restore them. Issue data and audit history are retained. Deleted issues are hidden from normal ORM queries. |

Sprint pages refresh the current day's snapshot when opened. To capture a snapshot
for every active sprint once per day even when nobody opens its page, schedule:

```powershell
flask snapshot-sprints
```

For example, Windows Task Scheduler can run this command daily using the project's
virtual-environment Python and the project directory as its working directory.

## Database utilities

```powershell
python view_db.py
python view_db.py issues
python backup_db.py
python -m pytest tests/test_database_features.py tests/test_migrations.py -q
```

`flask init-db` is useful for creating tables in a fresh local database, but
`flask db upgrade` is the migration-aware command for existing databases.
