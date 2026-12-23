"""Issue labels, links, subscriptions, and soft-delete management."""

import re

from flask import abort, flash, redirect, render_template, request, url_for
from flask_login import current_user, login_required
from sqlalchemy import func

from extensions import db
from models.activity import Activity
from models.issue import Issue
from models.issue_link import IssueLink, IssueWatcher
from models.label import Label
from routes.issues import _issue_or_404, issues_bp


@issues_bp.route('/<key>/watch', methods=['POST'])
@login_required
def toggle_issue_watch(key):
    """Follow or unfollow an issue for status and comment notifications."""
    issue = _issue_or_404(key)
    watching = IssueWatcher.query.filter_by(
        issue_id=issue.id,
        user_id=current_user.id,
    ).first()
    action = request.form.get('action')

    if action == 'watch' and not watching:
        db.session.add(IssueWatcher(issue_id=issue.id, user_id=current_user.id))
        db.session.commit()
        flash(f'You are now following {issue.issue_key}.', 'success')
    elif action == 'unwatch' and watching:
        db.session.delete(watching)
        db.session.commit()
        flash(f'You are no longer following {issue.issue_key}.', 'success')
    elif action not in ('watch', 'unwatch'):
        abort(400)
    else:
        flash('Your follow preference is already up to date.', 'info')

    return redirect(url_for('issues.view_issue', key=key))


@issues_bp.route('/<key>/labels', methods=['POST'])
@login_required
def add_issue_label(key):
    """Create or reuse a project label and attach it to the issue."""
    issue = _issue_or_404(key)
    name = request.form.get('name', '').strip()
    color = request.form.get('color', '#6B7280').strip()

    if not name or len(name) > 50:
        flash('Label names must be between 1 and 50 characters.', 'error')
        return redirect(url_for('issues.view_issue', key=key))
    if not re.fullmatch(r'#[0-9A-Fa-f]{6}', color):
        flash('Choose a valid six-digit hex label color.', 'error')
        return redirect(url_for('issues.view_issue', key=key))

    label = Label.query.filter(
        Label.project_id == issue.project_id,
        func.lower(Label.name) == name.lower(),
    ).first()
    if label is None:
        label = Label(project_id=issue.project_id, name=name, color=color.upper())
        db.session.add(label)
        db.session.flush()

    if label in issue.labels:
        flash(f'{issue.issue_key} already has the "{label.name}" label.', 'info')
    else:
        issue.labels.append(label)
        db.session.commit()
        flash(f'Added "{label.name}" to {issue.issue_key}.', 'success')
    return redirect(url_for('issues.view_issue', key=key))


@issues_bp.route('/<key>/labels/<int:label_id>/remove', methods=['POST'])
@login_required
def remove_issue_label(key, label_id):
    """Remove a project label from this issue without deleting the shared label."""
    issue = _issue_or_404(key)
    label = db.session.get(Label, label_id)
    if not label or label.project_id != issue.project_id:
        abort(404)
    if label in issue.labels:
        issue.labels.remove(label)
        db.session.commit()
    return redirect(url_for('issues.view_issue', key=key))


@issues_bp.route('/<key>/links', methods=['POST'])
@login_required
def add_issue_link(key):
    """Link another issue in the same project."""
    issue = _issue_or_404(key)
    linked_key = request.form.get('linked_issue_key', '').strip()
    link_type = request.form.get('link_type', IssueLink.TYPE_RELATED)

    if link_type not in IssueLink.VALID_TYPES:
        flash('Choose a valid issue link type.', 'error')
        return redirect(url_for('issues.view_issue', key=key))

    linked_issue = Issue.query.filter_by(
        issue_key=linked_key,
        project_id=issue.project_id,
    ).first()
    if not linked_issue:
        flash('Choose an active issue in the same project.', 'error')
        return redirect(url_for('issues.view_issue', key=key))
    if linked_issue.id == issue.id:
        flash('An issue cannot be linked to itself.', 'error')
        return redirect(url_for('issues.view_issue', key=key))

    existing = IssueLink.query.filter_by(
        issue_id=issue.id,
        linked_issue_id=linked_issue.id,
        link_type=link_type,
    ).first()
    if existing:
        flash('That issue link already exists.', 'info')
        return redirect(url_for('issues.view_issue', key=key))

    db.session.add(IssueLink(
        issue_id=issue.id,
        linked_issue_id=linked_issue.id,
        link_type=link_type,
        created_by_id=current_user.id,
    ))
    db.session.commit()
    flash(f'Linked {issue.issue_key} to {linked_issue.issue_key}.', 'success')
    return redirect(url_for('issues.view_issue', key=key))


@issues_bp.route('/<key>/links/<int:link_id>/remove', methods=['POST'])
@login_required
def remove_issue_link(key, link_id):
    """Remove an outgoing link from the current issue."""
    issue = _issue_or_404(key)
    link = IssueLink.query.filter_by(id=link_id, issue_id=issue.id).first()
    if not link:
        abort(404)
    db.session.delete(link)
    db.session.commit()
    flash('Issue link removed.', 'success')
    return redirect(url_for('issues.view_issue', key=key))


@issues_bp.route('/<key>/delete', methods=['POST'])
@login_required
def soft_delete_issue(key):
    """Move an issue to the admin-only trash without deleting its record."""
    if not current_user.is_admin:
        abort(403)
    issue = _issue_or_404(key)
    issue.soft_delete()
    db.session.add(Activity(
        issue_id=issue.id,
        project_id=issue.project_id,
        actor_id=current_user.id,
        event_type=Activity.EVT_ISSUE_DELETED,
        details=f'{issue.issue_key} moved to trash.',
    ))
    db.session.commit()
    flash(f'{issue.issue_key} moved to trash.', 'success')
    return redirect(url_for('issues.list_issues'))


@issues_bp.route('/trash')
@login_required
def issue_trash():
    """Show soft-deleted issues to administrators."""
    if not current_user.is_admin:
        abort(403)
    page = request.args.get('page', 1, type=int)
    pagination = Issue.query.execution_options(include_deleted=True).filter(
        Issue.deleted_at.isnot(None)
    ).order_by(Issue.deleted_at.desc()).paginate(page=page, per_page=20, error_out=False)
    return render_template('issues/trash.html', pagination=pagination, issues=pagination.items)


@issues_bp.route('/<key>/restore', methods=['POST'])
@login_required
def restore_issue(key):
    """Restore a soft-deleted issue from the admin-only trash."""
    if not current_user.is_admin:
        abort(403)
    issue = Issue.query.execution_options(include_deleted=True).filter_by(
        issue_key=key,
    ).first_or_404()
    if not issue.is_deleted:
        flash(f'{issue.issue_key} is already active.', 'info')
        return redirect(url_for('issues.view_issue', key=key))

    issue.restore()
    db.session.add(Activity(
        issue_id=issue.id,
        project_id=issue.project_id,
        actor_id=current_user.id,
        event_type=Activity.EVT_ISSUE_RESTORED,
        details=f'{issue.issue_key} restored from trash.',
    ))
    db.session.commit()
    flash(f'{issue.issue_key} restored.', 'success')
    return redirect(url_for('issues.view_issue', key=key))
