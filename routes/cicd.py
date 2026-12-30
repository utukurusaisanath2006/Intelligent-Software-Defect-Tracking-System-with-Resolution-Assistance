"""CI/CD & Deploys dashboard routes (Admin + Developer read view, Admin repo/webhook controls)."""

import re
import secrets
from flask import Blueprint, render_template, redirect, url_for, flash, request, abort, current_app
from flask_login import login_required, current_user

from extensions import db
from models.features import OutgoingWebhook, WebhookDelivery
from models.github_integration import GitHubIntegration, GitHubEvent, GitHubReference
from models.project import Project
from services import cicd_service
from services.notification_service import NotificationService
from services.webhook_service import WebhookService

cicd_bp = Blueprint('cicd', __name__)

REPO_RE = re.compile(r'^[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+$')


def _require_dev_or_admin():
    if not current_user.is_admin and not current_user.is_developer:
        abort(403)


def _require_admin():
    if not current_user.is_admin:
        abort(403)


@cicd_bp.route('/')
@login_required
def dashboard():
    """CI/CD & Deploys Dashboard — live GitHub Actions runs, DB/YAML fallback, webhooks, runtime health."""
    _require_dev_or_admin()

    force_refresh = request.args.get('refresh') == '1'
    selected_branch = request.args.get('branch', '').strip()

    runtime = cicd_service.get_runtime_snapshot()
    workflow = cicd_service.parse_workflow_stages(current_app.root_path)
    actions = cicd_service.fetch_github_actions_runs(runtime['repo'], force_refresh=force_refresh)

    all_runs = actions.get('runs') or []
    branches = sorted({b for b in (workflow.get('branches') or []) if b} | {r['branch'] for r in all_runs if r.get('branch')})
    if selected_branch:
        runs = [r for r in all_runs if r.get('branch') == selected_branch]
    else:
        runs = all_runs

    # Overall CI status derived from latest run on main (or latest run overall)
    latest_main = next((r for r in all_runs if r.get('branch') == 'main'), all_runs[0] if all_runs else None)
    if latest_main:
        conc = latest_main.get('conclusion') or latest_main.get('status')
        if conc == 'success':
            ci_status = {'label': 'Passing', 'state': 'success'}
        elif conc in ('failure', 'cancelled', 'timed_out'):
            ci_status = {'label': conc.replace('_', ' ').title(), 'state': 'danger'}
        else:
            ci_status = {'label': (latest_main.get('status') or 'Running').replace('_', ' ').title(), 'state': 'warning'}
    else:
        ci_status = {'label': 'No Live Data', 'state': 'muted'}

    integrations = GitHubIntegration.query.order_by(GitHubIntegration.created_at.desc()).all()
    events = GitHubEvent.query.order_by(GitHubEvent.received_at.desc()).limit(25).all()
    references = GitHubReference.query.order_by(GitHubReference.updated_at.desc()).limit(20).all()

    events_processed = GitHubEvent.query.filter_by(processing_status='processed').count()
    events_failed = GitHubEvent.query.filter(GitHubEvent.processing_status == 'failed').count()

    outgoing_hooks = OutgoingWebhook.query.order_by(OutgoingWebhook.created_at.desc()).all()
    recent_deliveries = WebhookDelivery.query.order_by(WebhookDelivery.delivered_at.desc()).limit(15).all()

    projects = Project.query.filter_by(status=Project.STATUS_ACTIVE).order_by(Project.name.asc()).all()
    webhook_url = request.url_root.rstrip('/') + '/webhooks/github'

    return render_template(
        'cicd/index.html',
        runtime=runtime,
        workflow=workflow,
        actions=actions,
        runs=runs,
        branches=branches,
        selected_branch=selected_branch,
        ci_status=ci_status,
        integrations=integrations,
        events=events,
        references=references,
        events_processed=events_processed,
        events_failed=events_failed,
        outgoing_hooks=outgoing_hooks,
        recent_deliveries=recent_deliveries,
        supported_events=OutgoingWebhook.SUPPORTED_EVENTS,
        projects=projects,
        webhook_url=webhook_url,
    )


@cicd_bp.route('/integrations/new', methods=['POST'])
@login_required
def add_integration():
    """Connect a GitHub repository (owner/repo) to an IntelliTrack project."""
    _require_admin()
    project_id = request.form.get('project_id', type=int)
    repo_full = request.form.get('repository_full_name', '').strip().strip('/')

    project = db.session.get(Project, project_id) if project_id else None
    if not project:
        flash('Please select a valid project.', 'error')
        return redirect(url_for('cicd.dashboard'))

    if not REPO_RE.match(repo_full):
        flash('Repository must be in owner/repo format (e.g., org/project).', 'error')
        return redirect(url_for('cicd.dashboard'))

    owner, name = repo_full.split('/', 1)
    existing = GitHubIntegration.query.filter_by(project_id=project.id, repository_full_name=repo_full).first()
    if existing:
        existing.is_active = True
        db.session.commit()
        flash(f'Repository {repo_full} is already connected (reactivated).', 'info')
        return redirect(url_for('cicd.dashboard'))

    integration = GitHubIntegration(
        project_id=project.id,
        repository_owner=owner,
        repository_name=name,
        repository_full_name=repo_full,
        repository_url=f'https://github.com/{repo_full}',
        is_active=True,
        connected_by=current_user.id,
    )
    db.session.add(integration)
    db.session.commit()
    flash(f'Connected {repo_full} to {project.name}.', 'success')
    return redirect(url_for('cicd.dashboard'))


@cicd_bp.route('/integrations/<int:integration_id>/toggle', methods=['POST'])
@login_required
def toggle_integration(integration_id):
    _require_admin()
    integration = GitHubIntegration.query.get_or_404(integration_id)
    integration.is_active = not integration.is_active
    db.session.commit()
    state = 'activated' if integration.is_active else 'paused'
    flash(f'{integration.repository_full_name} {state}.', 'success')
    return redirect(url_for('cicd.dashboard'))


@cicd_bp.route('/integrations/<int:integration_id>/delete', methods=['POST'])
@login_required
def delete_integration(integration_id):
    _require_admin()
    integration = GitHubIntegration.query.get_or_404(integration_id)
    name = integration.repository_full_name
    GitHubReference.query.filter_by(integration_id=integration.id).delete()
    GitHubEvent.query.filter_by(integration_id=integration.id).update({'integration_id': None})
    db.session.delete(integration)
    db.session.commit()
    flash(f'Disconnected {name}.', 'success')
    return redirect(url_for('cicd.dashboard'))


@cicd_bp.route('/webhooks/new', methods=['POST'])
@login_required
def add_webhook():
    """Register a new outgoing webhook."""
    _require_admin()
    name = request.form.get('name', '').strip()[:100]
    target_url = request.form.get('target_url', '').strip()[:500]
    secret = request.form.get('secret', '').strip()[:128] or secrets.token_hex(24)
    selected_events = [
        e for e in request.form.getlist('events')
        if e in OutgoingWebhook.SUPPORTED_EVENTS or e == '*'
    ]
    if not name:
        flash('Webhook name is required.', 'error')
        return redirect(url_for('cicd.dashboard'))

    ok, err = WebhookService.validate_target_url(target_url)
    if not ok:
        flash(err, 'error')
        return redirect(url_for('cicd.dashboard'))

    if not selected_events:
        selected_events = ['issue.created', 'issue.status_changed']

    hook = OutgoingWebhook(
        name=name,
        target_url=target_url,
        secret=secret,
        events=','.join(selected_events),
        is_active=True,
        created_by=current_user.id,
    )
    db.session.add(hook)
    db.session.commit()
    flash(f'Outgoing webhook "{name}" created.', 'success')
    return redirect(url_for('cicd.dashboard'))


@cicd_bp.route('/webhooks/<int:webhook_id>/toggle', methods=['POST'])
@login_required
def toggle_webhook(webhook_id):
    _require_admin()
    hook = OutgoingWebhook.query.get_or_404(webhook_id)
    hook.is_active = not hook.is_active
    db.session.commit()
    flash(f'Webhook "{hook.name}" {"enabled" if hook.is_active else "paused"}.', 'success')
    return redirect(url_for('cicd.dashboard'))


@cicd_bp.route('/webhooks/<int:webhook_id>/ping', methods=['POST'])
@login_required
def ping_webhook(webhook_id):
    _require_admin()
    hook = OutgoingWebhook.query.get_or_404(webhook_id)
    delivery = WebhookService.deliver(hook, 'ping', {'sent_by': current_user.username, 'message': 'IntelliTrack test ping'})
    if delivery.success:
        flash(f'Test ping to "{hook.name}" succeeded (HTTP {delivery.status_code}).', 'success')
    else:
        flash(f'Test ping to "{hook.name}" failed: {delivery.error_message or delivery.status_code}', 'error')
    return redirect(url_for('cicd.dashboard'))


@cicd_bp.route('/webhooks/<int:webhook_id>/delete', methods=['POST'])
@login_required
def delete_webhook(webhook_id):
    _require_admin()
    hook = OutgoingWebhook.query.get_or_404(webhook_id)
    name = hook.name
    db.session.delete(hook)
    db.session.commit()
    flash(f'Webhook "{name}" deleted.', 'success')
    return redirect(url_for('cicd.dashboard'))


@cicd_bp.route('/deadlines/check', methods=['POST'])
@login_required
def check_deadlines():
    """Manually trigger approaching/overdue deadline alerts."""
    _require_admin()
    result = NotificationService.check_and_notify_deadlines()
    flash(
        f"Deadline check complete: {result['overdue_alerts']} overdue, {result['approaching_alerts']} approaching alert(s) sent.",
        'success',
    )
    return redirect(url_for('cicd.dashboard'))
