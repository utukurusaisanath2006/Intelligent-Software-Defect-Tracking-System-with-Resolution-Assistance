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

from flask import current_app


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