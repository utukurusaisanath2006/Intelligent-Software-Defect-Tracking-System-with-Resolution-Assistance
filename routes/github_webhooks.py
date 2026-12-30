"""GitHub webhook endpoints."""

import json

from flask import Blueprint, request, jsonify, current_app
from extensions import csrf
from services.github_service import GitHubService

github_webhooks_bp = Blueprint(
    'github_webhooks',
    __name__,
    url_prefix='/webhooks/github'
)


@github_webhooks_bp.route('', methods=['POST'])
@csrf.exempt
def receive_webhook():
    """Receive and validate GitHub webhook deliveries."""

    payload = request.get_data()
    signature = request.headers.get('X-Hub-Signature-256')
    delivery_id = request.headers.get('X-GitHub-Delivery')
    event_type = request.headers.get('X-GitHub-Event')

    if not delivery_id or not event_type:
        return jsonify({'error': 'Missing GitHub webhook headers'}), 400

    if not GitHubService.verify_webhook_signature(payload, signature):
        current_app.logger.warning(
            'Rejected GitHub webhook: invalid signature.'
        )
        return jsonify({'error': 'Invalid webhook signature'}), 401

    try:
        data = json.loads(payload)
    except (ValueError, UnicodeDecodeError):
        return jsonify({'error': 'Invalid JSON payload'}), 400

    action = data.get('action')

    repository = data.get('repository') or {}
    repository_name = repository.get('full_name')

    integration = None

    if repository_name:
        integration = GitHubService.get_repository_integration(
            repository_name
        )

    event, created = GitHubService.record_webhook_event(
        delivery_id=delivery_id,
        event_type=event_type,
        action=action,
        integration_id=integration.id if integration else None,
    )

    if not created:
        return jsonify({
            'message': 'Duplicate webhook delivery ignored',
            'delivery_id': delivery_id,
        }), 200

    if not integration:
        GitHubService.complete_webhook_event(
            event,
            error_message='Repository is not connected to IntelliTrack.'
        )
        return jsonify({
            'message': 'Repository is not connected',
        }), 202

    linked_keys = GitHubService.process_webhook_payload(
        integration=integration,
        event_type=event_type,
        action=action,
        data=data,
    )
    GitHubService.complete_webhook_event(event)

    return jsonify({
        'message': 'Webhook received successfully',
        'event': event_type,
        'action': action,
        'linked_issues': linked_keys,
    }), 200