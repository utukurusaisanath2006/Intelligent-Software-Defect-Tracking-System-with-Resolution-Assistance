"""GitHub integration service — repository and webhook business logic."""

from datetime import datetime, timezone

from sqlalchemy.exc import IntegrityError

from extensions import db
from models.github_integration import (
    GitHubIntegration,
    GitHubEvent,
    GitHubReference,
)
import hashlib
import hmac
import re

from flask import current_app

ISSUE_KEY_RE = re.compile(r'\b([A-Z]{2,10}-\d+)\b')


class GitHubService:
    """Business logic for GitHub repository integrations."""

    @staticmethod
    def get_integration(integration_id):
        """Get an active GitHub integration by ID."""
        return GitHubIntegration.query.filter_by(
            id=integration_id,
            is_active=True
        ).first()

    @staticmethod
    def get_repository_integration(repository_full_name):
        """Find an active integration using owner/repository."""
        return GitHubIntegration.query.filter_by(
            repository_full_name=repository_full_name,
            is_active=True
        ).first()

    @staticmethod
    def record_webhook_event(
        delivery_id,
        event_type,
        action=None,
        integration_id=None
    ):
        """
        Store a webhook delivery.

        Returns:
            (event, created)
            created=False means the delivery was already recorded.
        """
        existing = GitHubEvent.query.filter_by(
            delivery_id=delivery_id
        ).first()

        if existing:
            return existing, False

        event = GitHubEvent(
            delivery_id=delivery_id,
            event_type=event_type,
            action=action,
            integration_id=integration_id,
            processing_status='received',
            received_at=datetime.now(timezone.utc).replace(tzinfo=None),
        )

        db.session.add(event)

        try:
            db.session.commit()
            return event, True
        except IntegrityError:
            # Protect against simultaneous duplicate webhook deliveries.
            db.session.rollback()

            existing = GitHubEvent.query.filter_by(
                delivery_id=delivery_id
            ).first()

            if existing:
                return existing, False

            raise

    @staticmethod
    def complete_webhook_event(event, error_message=None):
        """Update webhook processing status."""
        event.processing_status = (
            'failed' if error_message else 'processed'
        )
        event.error_message = error_message
        event.processed_at = (
            datetime.now(timezone.utc).replace(tzinfo=None)
        )

        db.session.commit()
        return event

    @staticmethod
    def link_reference(
        integration,
        issue,
        reference_type,
        external_id,
        url,
        github_number=None,
        title=None,
        state=None,
        commit_sha=None,
        branch_name=None,
    ):
        """Create or update a GitHub reference linked to an IntelliTrack issue."""

        reference = GitHubReference.query.filter_by(
            integration_id=integration.id,
            reference_type=reference_type,
            external_id=str(external_id),
        ).first()

        if reference is None:
            reference = GitHubReference(
                integration_id=integration.id,
                issue_id=issue.id,
                reference_type=reference_type,
                external_id=str(external_id),
            )
            db.session.add(reference)

        reference.issue_id = issue.id
        reference.url = url
        reference.github_number = github_number
        reference.title = title
        reference.state = state
        reference.commit_sha = commit_sha
        reference.branch_name = branch_name
        reference.updated_at = (
            datetime.now(timezone.utc).replace(tzinfo=None)
        )

        db.session.commit()
        return reference

    @staticmethod
    def verify_webhook_signature(payload, signature):
        """
        Verify GitHub webhook signature using HMAC-SHA256.

        Args:
            payload: Raw request body in bytes.
            signature: Value of X-Hub-Signature-256 header.

        Returns:
            True if valid, otherwise False.
        """
        secret = current_app.config.get('GITHUB_WEBHOOK_SECRET')

        if not secret or not signature:
            return False

        if isinstance(secret, str):
            secret = secret.encode('utf-8')

        if not signature.startswith('sha256='):
            return False

        expected_signature = 'sha256=' + hmac.new(
            secret,
            payload,
            hashlib.sha256
        ).hexdigest()

        return hmac.compare_digest(
            expected_signature,
            signature
        )

    @staticmethod
    def extract_issue_keys(*texts):
        """Extract unique IntelliTrack issue keys (e.g. CORE-12) from text snippets."""
        keys = []
        seen = set()
        for text in texts:
            if not text:
                continue
            for match in ISSUE_KEY_RE.findall(str(text)):
                if match not in seen:
                    seen.add(match)
                    keys.append(match)
        return keys

    @classmethod
    def process_webhook_payload(cls, integration, event_type, action, data):
        """
        Parse GitHub push, pull_request, and workflow_run payloads to auto-link
        matching IntelliTrack issues in the connected project via GitHubReference.
        Returns list of linked issue keys.
        """
        from models.activity import Activity
        from models.issue import Issue

        linked_keys = []
        if not integration or not isinstance(data, dict):
            return linked_keys

        def _find_project_issues(keys):
            if not keys:
                return []
            return Issue.query.filter(
                Issue.project_id == integration.project_id,
                Issue.issue_key.in_(keys),
            ).all()

        if event_type == 'push':
            branch = (data.get('ref') or '').replace('refs/heads/', '')
            for commit in (data.get('commits') or [])[:30]:
                sha = (commit.get('id') or '')[:40]
                msg = commit.get('message') or ''
                title = msg.splitlines()[0][:280] if msg else f'Commit {sha[:7]}'
                url = commit.get('url') or f'{integration.repository_url}/commit/{sha}'
                keys = cls.extract_issue_keys(msg)
                for issue in _find_project_issues(keys):
                    cls.link_reference(
                        integration=integration,
                        issue=issue,
                        reference_type='commit',
                        external_id=sha or title,
                        url=url,
                        title=title,
                        state='committed',
                        commit_sha=sha,
                        branch_name=branch[:200],
                    )
                    db.session.add(Activity(
                        issue_id=issue.id,
                        project_id=issue.project_id,
                        actor_id=integration.connected_by,
                        event_type=Activity.EVT_UPDATED,
                        field_name='github_commit',
                        new_value=f'{sha[:7]} ({branch})' if branch else sha[:7],
                        details=f'Linked GitHub commit {sha[:7]}: {title[:120]}',
                    ))
                    db.session.commit()
                    linked_keys.append(issue.issue_key)

        elif event_type == 'pull_request':
            pr = data.get('pull_request') or {}
            pr_number = data.get('number') or pr.get('number')
            pr_title = (pr.get('title') or f'PR #{pr_number}')[:280]
            pr_body = pr.get('body') or ''
            pr_url = pr.get('html_url') or f'{integration.repository_url}/pull/{pr_number}'
            branch = ((pr.get('head') or {}).get('ref') or '')[:200]
            state = 'merged' if pr.get('merged') else (pr.get('state') or action or 'open')
            sha = ((pr.get('head') or {}).get('sha') or '')[:40]
            keys = cls.extract_issue_keys(pr_title, pr_body, branch)
            for issue in _find_project_issues(keys):
                cls.link_reference(
                    integration=integration,
                    issue=issue,
                    reference_type='pull_request',
                    external_id=str(pr_number or pr_url),
                    url=pr_url,
                    github_number=pr_number,
                    title=pr_title,
                    state=state[:30],
                    commit_sha=sha,
                    branch_name=branch,
                )
                db.session.add(Activity(
                    issue_id=issue.id,
                    project_id=issue.project_id,
                    actor_id=integration.connected_by,
                    event_type=Activity.EVT_UPDATED,
                    field_name='github_pr',
                    new_value=f'#{pr_number} ({state})',
                    details=f'Linked GitHub PR #{pr_number} [{state}]: {pr_title[:120]}',
                ))
                db.session.commit()
                linked_keys.append(issue.issue_key)

        elif event_type == 'workflow_run':
            run = data.get('workflow_run') or {}
            from services.webhook_service import WebhookService
            WebhookService.dispatch_event('build.received', {
                'repository': integration.repository_full_name,
                'workflow': run.get('name'),
                'status': run.get('status'),
                'conclusion': run.get('conclusion'),
                'branch': run.get('head_branch'),
                'url': run.get('html_url'),
            })

        return linked_keys