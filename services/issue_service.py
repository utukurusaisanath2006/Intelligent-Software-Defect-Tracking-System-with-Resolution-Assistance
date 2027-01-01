"""Issue service — business logic for issue CRUD and queries."""

from datetime import datetime, timezone
from sqlalchemy import or_, func
from extensions import db
from models.issue import Issue
from models.activity import Activity
from models.project import Project, ProjectMembership
from models.user import User


class IssueService:
    """Issue management business logic."""

    @staticmethod
    def create_issue(data, reporter, project):
        """
        Create a new issue.

        Args:
            data: dict with issue fields
            reporter: User who is reporting
            project: Project the issue belongs to

        Returns:
            Issue instance
        """
        issue_key = project.generate_issue_key()

        issue = Issue(
            issue_key=issue_key,
            title=data.get('title', '').strip(),
            description=data.get('description', '').strip(),
            issue_type=data.get('issue_type', Issue.TYPE_BUG),
            category=data.get('category', 'other'),
            severity=data.get('severity', Issue.SEV_MINOR),
            predicted_severity=data.get('predicted_severity'),
            priority=data.get('priority', Issue.PRI_MEDIUM),
            status=Issue.STATUS_REPORTED,
            component=data.get('component', '').strip(),
            environment=data.get('environment', '').strip(),
            browser=data.get('browser', '').strip()[:100],
            os_info=data.get('os_info', '').strip()[:100],
            app_version=data.get('app_version', '').strip()[:60],
            due_date=data.get('due_date'),
            parent_id=data.get('parent_id'),
            backlog_order=data.get('backlog_order', 0) or 0,
            steps_to_reproduce=data.get('steps_to_reproduce', '').strip(),
            expected_result=data.get('expected_result', '').strip(),
            actual_result=data.get('actual_result', '').strip(),
            project_id=project.id,
            reporter_id=reporter.id,
        )

        db.session.add(issue)
        db.session.flush()  # Get the ID

        # Record activity
        activity = Activity(
            issue_id=issue.id,
            project_id=project.id,
            actor_id=reporter.id,
            event_type=Activity.EVT_CREATED,
            details=f"Issue {issue_key} created: {issue.title}",
        )
        db.session.add(activity)

        # Notify project members
        from services.notification_service import NotificationService
        NotificationService.notify_issue_created(issue, reporter)

        db.session.commit()

        from services.webhook_service import WebhookService
        WebhookService.dispatch_event('issue.created', {
            'issue_key': issue.issue_key,
            'title': issue.title,
            'issue_type': issue.issue_type,
            'severity': issue.severity,
            'priority': issue.priority,
            'project': project.key,
            'reporter': reporter.username,
        })
        return issue

    @staticmethod
    def update_issue(issue, data, user):
        """
        Update issue fields. Tracks changes in activity log.

        Returns:
            (Issue, list_of_changes)
        """
        changes = []
        tracked_fields = [
            'title', 'description', 'issue_type', 'category', 'severity',
            'priority', 'component', 'environment', 'browser', 'os_info',
            'app_version', 'due_date', 'parent_id', 'steps_to_reproduce',
            'expected_result', 'actual_result', 'root_cause', 'resolution_notes',
        ]

        for field in tracked_fields:
            if field in data:
                old_val = getattr(issue, field, '')
                new_val = data[field].strip() if isinstance(data[field], str) else data[field]
                if old_val != new_val:
                    setattr(issue, field, new_val)
                    changes.append((field, str(old_val)[:200], str(new_val)[:200]))
                    activity = Activity(
                        issue_id=issue.id,
                        project_id=issue.project_id,
                        actor_id=user.id,
                        event_type=Activity.EVT_UPDATED,
                        field_name=field,
                        old_value=str(old_val)[:200],
                        new_value=str(new_val)[:200],
                    )
                    db.session.add(activity)

        issue.updated_at = datetime.now(timezone.utc).replace(tzinfo=None)
        db.session.commit()
        return issue, changes

    @staticmethod
    def get_issues(filters=None, page=1, per_page=20, sort_by='created_at', sort_dir='desc', user=None):
        """
        Query issues with filtering, sorting, and pagination.

        Returns:
            SQLAlchemy pagination object
        """
        query = Issue.query

        # Project access filter
        if user and not user.is_admin:
            accessible_projects = db.select(ProjectMembership.project_id).where(
                ProjectMembership.user_id == user.id
            )
            query = query.filter(Issue.project_id.in_(accessible_projects))

        if filters:
            if not filters.get('show_archived'):
                query = query.filter(Issue.is_archived.is_(False))
            if filters.get('project_id'):
                query = query.filter(Issue.project_id == int(filters['project_id']))
            if filters.get('status'):
                query = query.filter(Issue.status == filters['status'])
            if filters.get('severity'):
                query = query.filter(Issue.severity == filters['severity'])
            if filters.get('priority'):
                query = query.filter(Issue.priority == filters['priority'])
            if filters.get('issue_type'):
                query = query.filter(Issue.issue_type == filters['issue_type'])
            if filters.get('assignee_id'):
                query = query.filter(Issue.assignee_id == int(filters['assignee_id']))
            if filters.get('reporter_id'):
                query = query.filter(Issue.reporter_id == int(filters['reporter_id']))
            if filters.get('label_id'):
                from models.features import Label
                query = query.filter(Issue.labels.any(Label.id == int(filters['label_id'])))
            if filters.get('due_state') == 'overdue':
                today = datetime.now(timezone.utc).date()
                query = query.filter(
                    Issue.due_date.isnot(None),
                    Issue.due_date < today,
                    Issue.status.in_(Issue.OPEN_STATUSES),
                )
            elif filters.get('due_state') == 'due_soon':
                from datetime import timedelta
                today = datetime.now(timezone.utc).date()
                query = query.filter(
                    Issue.due_date.isnot(None),
                    Issue.due_date >= today,
                    Issue.due_date <= today + timedelta(days=2),
                    Issue.status.in_(Issue.OPEN_STATUSES),
                )
            if filters.get('search'):
                search = f"%{filters['search']}%"
                query = query.filter(
                    or_(
                        Issue.title.ilike(search),
                        Issue.issue_key.ilike(search),
                        Issue.description.ilike(search),
                    )
                )
        else:
            query = query.filter(Issue.is_archived.is_(False))

        # Sorting
        sort_column = getattr(Issue, sort_by, Issue.created_at)
        if sort_dir == 'asc':
            query = query.order_by(sort_column.asc())
        else:
            query = query.order_by(sort_column.desc())

        return query.paginate(page=page, per_page=per_page, error_out=False)

    @staticmethod
    def get_issue_by_key(key):
        """Find issue by its human-readable key."""
        return Issue.query.filter_by(issue_key=key).first()

    @staticmethod
    def assign_issue(issue, assignee, actor, details=None):
        """Assign or reassign an issue and notify relevant users."""

        old_assignee_name = issue.assignee.full_name if issue.assignee else 'Unassigned'
        new_assignee_name = assignee.full_name if assignee else 'Unassigned'

        old_assignee_id = issue.assignee_id
        issue.assignee_id = assignee.id if assignee else None
        issue.updated_at = datetime.now(timezone.utc).replace(tzinfo=None)

        # If newly assigned and still in reported/triaging, move to assigned.
        if assignee and issue.status in ['reported', 'triaging']:
            issue.status = 'assigned'

        activity = Activity(
            issue_id=issue.id,
            project_id=issue.project_id,
            actor_id=actor.id,
            event_type=Activity.EVT_ASSIGNED,
            field_name='assignee',
            old_value=old_assignee_name,
            new_value=new_assignee_name,
            details=details or f"Issue assigned to {new_assignee_name}",
        )
        db.session.add(activity)

        from services.notification_service import NotificationService

        # Notify the assigned developer (existing functionality).
        if assignee and assignee.id != actor.id:
            NotificationService.notify_issue_assigned(
                issue, assignee, actor
            )

        # Notify other active admins when the assignment changes.
        if assignee and old_assignee_id != assignee.id:
            admins = User.query.filter_by(
                role=User.ROLE_ADMIN,
                is_active=True
            ).all()

            for admin in admins:
                if admin.id == actor.id:
                    continue

                NotificationService.create_notification(
                    user_id=admin.id,
                    issue_id=issue.id,
                    n_type='assigned',
                    message=(
                        f"Issue {issue.issue_key} has been assigned to "
                        f"{assignee.full_name}."
                    )
                )

        db.session.commit()
        from services.webhook_service import WebhookService
        WebhookService.dispatch_event('issue.assigned', {
            'issue_key': issue.issue_key,
            'old_assignee': old_assignee_name,
            'new_assignee': new_assignee_name,
            'actor': actor.username,
        })
        return issue

    @staticmethod
    def get_user_issues(user, role_filter=None):
        """Get issues relevant to a user based on role."""
        if role_filter == 'reported':
            return Issue.query.filter_by(reporter_id=user.id).order_by(Issue.updated_at.desc())
        elif role_filter == 'assigned':
            return Issue.query.filter_by(assignee_id=user.id).order_by(Issue.updated_at.desc())
        elif role_filter == 'verification':
            return Issue.query.filter_by(
                reporter_id=user.id, status='qa_verification'
            ).order_by(Issue.updated_at.desc())
        else:
            return Issue.query.filter(
                or_(Issue.reporter_id == user.id, Issue.assignee_id == user.id)
            ).order_by(Issue.updated_at.desc())

    @staticmethod
    def search_issues(query_string, project_id=None, limit=20, user=None):
        """Search issues by title or key, scoped to the user's accessible projects in SQL."""
        search = f"%{query_string}%"
        query = Issue.query.filter(
            or_(
                Issue.title.ilike(search),
                Issue.issue_key.ilike(search),
            )
        )
        if user is not None and not user.is_admin:
            member_project_ids = db.session.query(ProjectMembership.project_id).filter(
                ProjectMembership.user_id == user.id
            )
            query = query.filter(Issue.project_id.in_(member_project_ids))
        if project_id:
            query = query.filter(Issue.project_id == project_id)
        return query.order_by(Issue.updated_at.desc()).limit(limit).all()

    @staticmethod
    def get_similar_issues(issue, limit=5):
        """Find similar issues: TF-IDF cosine similarity, keyword matching as the fallback."""
        if not issue.title:
            return []

        from services import ml_service
        ranked = ml_service.find_similar(issue, limit=limit)
        if ranked is not None:
            if not ranked:
                return []
            by_id = {i.id: i for i in Issue.query.filter(Issue.id.in_([r[0] for r in ranked])).all()}
            results = []
            for issue_id, score in ranked:
                match = by_id.get(issue_id)
                if match is not None:
                    match.similarity = round(score, 3)
                    results.append(match)
            return results

        words = issue.title.lower().split()
        # Use significant words (>3 chars)
        keywords = [w for w in words if len(w) > 3][:5]

        if not keywords:
            return []

        conditions = []
        for kw in keywords:
            conditions.append(Issue.title.ilike(f"%{kw}%"))
            conditions.append(Issue.description.ilike(f"%{kw}%"))

        similar = Issue.query.filter(
            Issue.id != issue.id,
            Issue.project_id == issue.project_id,
            or_(*conditions)
        ).order_by(Issue.created_at.desc()).limit(limit).all()

        return similar

    @staticmethod
    def archive_issue(issue, actor):
        """Soft-archive an issue and record audit activity."""
        issue.is_archived = True
        issue.archived_at = datetime.now(timezone.utc).replace(tzinfo=None)
        issue.updated_at = issue.archived_at
        db.session.add(Activity(
            issue_id=issue.id,
            project_id=issue.project_id,
            actor_id=actor.id,
            event_type=Activity.EVT_UPDATED,
            field_name='is_archived',
            old_value='false',
            new_value='true',
            details=f'Issue {issue.issue_key} archived by {actor.full_name}',
        ))
        db.session.commit()
        return issue

    @staticmethod
    def restore_issue(issue, actor):
        """Restore a soft-archived issue."""
        issue.is_archived = False
        issue.archived_at = None
        issue.updated_at = datetime.now(timezone.utc).replace(tzinfo=None)
        db.session.add(Activity(
            issue_id=issue.id,
            project_id=issue.project_id,
            actor_id=actor.id,
            event_type=Activity.EVT_UPDATED,
            field_name='is_archived',
            old_value='true',
            new_value='false',
            details=f'Issue {issue.issue_key} restored by {actor.full_name}',
        ))
        db.session.commit()
        return issue

    @staticmethod
    def merge_duplicate(duplicate, target, actor):
        """
        Merge a duplicate issue into a canonical target issue in the same project:
        moves comments, attachments, labels, and GitHub references; links merged_into_id;
        closes duplicate; logs audit trail on both issues.
        """
        from models.attachment import Attachment
        from models.comment import Comment
        from models.github_integration import GitHubReference

        if duplicate.id == target.id:
            return False, 'Cannot merge an issue into itself.'
        if duplicate.project_id != target.project_id:
            return False, 'Issues must belong to the same project to merge.'
        if duplicate.merged_into_id is not None:
            return False, f'{duplicate.issue_key} has already been merged.'

        now = datetime.now(timezone.utc).replace(tzinfo=None)
        Comment.query.filter_by(issue_id=duplicate.id).update({'issue_id': target.id})
        Attachment.query.filter_by(issue_id=duplicate.id).update({'issue_id': target.id})
        existing_refs = {
            (r.integration_id, r.reference_type, r.external_id)
            for r in GitHubReference.query.filter_by(issue_id=target.id).all()
        }
        for ref in GitHubReference.query.filter_by(issue_id=duplicate.id).all():
            if (ref.integration_id, ref.reference_type, ref.external_id) not in existing_refs:
                ref.issue_id = target.id

        existing_label_ids = {lbl.id for lbl in target.labels}
        for lbl in list(duplicate.labels):
            if lbl.id not in existing_label_ids:
                target.labels.append(lbl)

        duplicate.merged_into_id = target.id
        duplicate.status = Issue.STATUS_CLOSED
        duplicate.resolved_at = duplicate.resolved_at or now
        duplicate.is_archived = True
        duplicate.archived_at = now
        duplicate.updated_at = now
        target.updated_at = now

        db.session.add(Comment(
            issue_id=target.id,
            author_id=actor.id,
            body=f'Merged duplicate issue {duplicate.issue_key} ("{duplicate.title}") into {target.issue_key}.',
        ))
        db.session.add(Activity(
            issue_id=duplicate.id,
            project_id=duplicate.project_id,
            actor_id=actor.id,
            event_type=Activity.EVT_STATUS_CHANGED,
            field_name='merged_into',
            old_value='',
            new_value=target.issue_key,
            details=f'Merged into canonical issue {target.issue_key} and closed.',
        ))
        db.session.add(Activity(
            issue_id=target.id,
            project_id=target.project_id,
            actor_id=actor.id,
            event_type=Activity.EVT_UPDATED,
            field_name='merged_duplicate',
            old_value='',
            new_value=duplicate.issue_key,
            details=f'Duplicate issue {duplicate.issue_key} merged into this issue.',
        ))
        db.session.commit()
        return True, f'Merged {duplicate.issue_key} into {target.issue_key}.'

    @staticmethod
    def record_recently_viewed(user, issue, max_items=10):
        """Upsert a recently-viewed record for user & issue, keeping the latest max_items."""
        from models.features import RecentlyViewedIssue
        if not user or not issue:
            return
        now = datetime.now(timezone.utc).replace(tzinfo=None)
        rec = RecentlyViewedIssue.query.filter_by(user_id=user.id, issue_id=issue.id).first()
        if rec:
            rec.viewed_at = now
        else:
            db.session.add(RecentlyViewedIssue(user_id=user.id, issue_id=issue.id, viewed_at=now))
        db.session.commit()

        extras = RecentlyViewedIssue.query.filter_by(user_id=user.id).order_by(
            RecentlyViewedIssue.viewed_at.desc()
        ).offset(max_items).all()
        if extras:
            for item in extras:
                db.session.delete(item)
            db.session.commit()

    @staticmethod
    def get_recently_viewed(user, limit=6):
        """Return latest viewed accessible issues for the user."""
        from models.features import RecentlyViewedIssue
        if not user:
            return []
        rows = RecentlyViewedIssue.query.filter_by(user_id=user.id).order_by(
            RecentlyViewedIssue.viewed_at.desc()
        ).limit(limit * 2).all()
        issues = []
        for r in rows:
            if r.issue and not r.issue.is_archived and user.has_project_access(r.issue.project_id):
                issues.append(r.issue)
            if len(issues) >= limit:
                break
        return issues
