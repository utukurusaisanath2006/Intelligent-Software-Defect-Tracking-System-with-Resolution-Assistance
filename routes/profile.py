"""User profile routes for viewing and updating personal details and password."""

from datetime import datetime, timezone
from flask import Blueprint, render_template, redirect, url_for, flash, request, session
from flask_login import login_required, current_user, logout_user
from extensions import db
from models.user import User
from models.project import Project, ProjectMembership
from models.activity import Activity
from services.user_service import delete_member_account

profile_bp = Blueprint('profile', __name__)


def _build_profile_context():
    """Assemble project memberships and activity statistics for the current user."""
    if current_user.is_admin:
        projects = Project.query.filter_by(status=Project.STATUS_ACTIVE).all()
    else:
        projects = Project.query.join(ProjectMembership).filter(
            ProjectMembership.user_id == current_user.id,
            Project.status == Project.STATUS_ACTIVE,
        ).all()

    stats = {
        'reported_count': current_user.reported_issues.count(),
        'assigned_count': current_user.assigned_issues.count(),
        'comments_count': current_user.comments.count(),
    }

    return {
        'user': current_user,
        'projects': projects,
        'stats': stats,
        'gender_options': User.VALID_GENDERS,
    }


@profile_bp.route('/', methods=['GET', 'POST'])
@login_required
def view_profile():
    """View and update current user's profile details."""
    if request.method == 'POST':
        first_name = request.form.get('first_name', '').strip()
        last_name = request.form.get('last_name', '').strip()
        username = request.form.get('username', '').strip()
        email = request.form.get('email', '').strip().lower()
        gender = request.form.get('gender', '').strip()
        phone = request.form.get('phone', '').strip()
        job_title = request.form.get('job_title', '').strip()
        department = request.form.get('department', '').strip()
        location = request.form.get('location', '').strip()
        bio = request.form.get('bio', '').strip()

        if not first_name or not username or not email:
            flash('First name, username, and email are required.', 'error')
            return render_template('profile/index.html', **_build_profile_context())

        if '@' not in email or '.' not in email.split('@')[-1]:
            flash('Please enter a valid email address.', 'error')
            return render_template('profile/index.html', **_build_profile_context())

        valid_gender_keys = {k for k, _ in User.VALID_GENDERS}
        if gender not in valid_gender_keys:
            gender = ''

        existing_username = User.query.filter(
            User.username == username,
            User.id != current_user.id,
        ).first()
        if existing_username:
            flash('That username is already taken by another user.', 'error')
            return render_template('profile/index.html', **_build_profile_context())

        existing_email = User.query.filter(
            User.email == email,
            User.id != current_user.id,
        ).first()
        if existing_email:
            flash('That email address is already registered to another user.', 'error')
            return render_template('profile/index.html', **_build_profile_context())

        current_user.first_name = first_name
        current_user.last_name = last_name
        current_user.username = username
        current_user.email = email
        current_user.gender = gender
        current_user.phone = phone[:30]
        current_user.job_title = job_title[:100]
        current_user.department = department[:100]
        current_user.location = location[:100]
        current_user.bio = bio
        current_user.notify_assigned = bool(request.form.get('notify_assigned'))
        current_user.notify_status = bool(request.form.get('notify_status'))
        current_user.notify_comment = bool(request.form.get('notify_comment'))
        current_user.notify_transfer = bool(request.form.get('notify_transfer'))
        current_user.updated_at = datetime.now(timezone.utc).replace(tzinfo=None)

        act = Activity(
            actor_id=current_user.id,
            event_type=Activity.EVT_USER_UPDATED,
            details=f"User {current_user.username} updated their profile details",
        )
        db.session.add(act)
        db.session.commit()

        flash('Profile details updated successfully.', 'success')
        return redirect(url_for('profile.view_profile'))

    return render_template('profile/index.html', **_build_profile_context())


@profile_bp.route('/password', methods=['POST'])
@login_required
def change_password():
    """Change current user's password after verifying their current password."""
    current_password = request.form.get('current_password', '')
    new_password = request.form.get('new_password', '')
    confirm_password = request.form.get('confirm_password', '')

    if not current_password or not new_password or not confirm_password:
        flash('All password fields are required.', 'error')
        return redirect(url_for('profile.view_profile'))

    if not current_user.check_password(current_password):
        flash('Current password is incorrect.', 'error')
        return redirect(url_for('profile.view_profile'))

    if len(new_password) < 6:
        flash('New password must be at least 6 characters long.', 'error')
        return redirect(url_for('profile.view_profile'))

    if new_password != confirm_password:
        flash('New password and confirmation do not match.', 'error')
        return redirect(url_for('profile.view_profile'))

    current_user.set_password(new_password)
    current_user.updated_at = datetime.now(timezone.utc).replace(tzinfo=None)

    act = Activity(
        actor_id=current_user.id,
        event_type=Activity.EVT_USER_UPDATED,
        details=f"User {current_user.username} changed their password",
    )
    db.session.add(act)
    db.session.commit()

    flash('Your password has been updated successfully.', 'success')
    return redirect(url_for('profile.view_profile'))


@profile_bp.route('/delete', methods=['POST'])
@login_required
def delete_own_account():
    """Allow non-admin members to permanently delete their own account."""
    if current_user.is_admin:
        flash('Administrator accounts cannot be deleted.', 'error')
        return redirect(url_for('profile.view_profile'))

    confirm_password = request.form.get('confirm_password', '')
    if not confirm_password or not current_user.check_password(confirm_password):
        flash('Current password is required to delete your account.', 'error')
        return redirect(url_for('profile.view_profile'))

    user_to_delete = db.session.get(User, current_user.id)
    try:
        delete_member_account(user_to_delete)
    except ValueError as exc:
        flash(str(exc), 'error')
        return redirect(url_for('profile.view_profile'))

    logout_user()
    session.clear()
    flash('Your account has been permanently deleted.', 'info')
    return redirect(url_for('auth.login'))
