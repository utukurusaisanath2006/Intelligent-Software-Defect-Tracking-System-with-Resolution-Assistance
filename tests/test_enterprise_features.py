"""End-to-end tests covering enterprise features 18 through 24."""

import io
import json
from datetime import datetime, timedelta, timezone

from extensions import db
from models.enterprise import ApprovalRequest, RolePermission, SystemConfigOption
from models.issue import Issue
from models.project import ProjectMembership
from models.user import User
from services.workflow_service import WorkflowService
from tests.conftest import login


def test_pm_and_qa_roles_and_permission_matrix(client, sample_data):
    pm = User(
        username='pm_test', email='pm@test.dev', password='Password123!',
        first_name='Pat', last_name='Manager', role=User.ROLE_PROJECT_MANAGER, email_verified=True,
    )
    qa = User(
        username='qa_test', email='qa@test.dev', password='Password123!',
        first_name='Quinn', last_name='Tester', role=User.ROLE_QA_ENGINEER, email_verified=True,
    )
    db.session.add_all([pm, qa])
    db.session.flush()
    db.session.add(ProjectMembership(user_id=pm.id, project_id=sample_data['proj1'].id, role='manager'))
    db.session.add(ProjectMembership(user_id=qa.id, project_id=sample_data['proj1'].id, role='member'))
    db.session.commit()

    assert pm.is_project_manager and pm.is_staff
    assert qa.is_qa_engineer and qa.is_staff
    assert pm.has_permission('manage_sprints') is True
    assert qa.has_permission('approve_issues') is True

    # Workflow transitions respect PM and QA roles
    issue = sample_data['issue1']
    issue.status = Issue.STATUS_REPORTED
    db.session.commit()
    assert 'triaging' in WorkflowService.get_available_transitions(issue, pm)
    issue.status = Issue.STATUS_QA_VERIFICATION
    db.session.commit()
    assert 'resolved' in WorkflowService.get_available_transitions(issue, qa)

    # Admin toggles permission matrix
    login(client, 'admin@test.dev')
    page = client.get('/admin/permissions')
    assert page.status_code == 200
    client.post('/admin/permissions', data={'perm__developer__approve_issues': '1'})
    assert RolePermission.query.filter_by(role='developer', permission='approve_issues').one().allowed is True
    assert sample_data['dev'].has_permission('approve_issues') is True


def test_agile_hierarchy_epic_story_task(client, sample_data):
    login(client, 'admin@test.dev')
    epic_res = client.post('/issues/new', data={
        'project_id': sample_data['proj1'].id,
        'title': 'Checkout Redesign Epic',
        'issue_type': 'epic',
    }, follow_redirects=True)
    assert epic_res.status_code == 200
    epic = Issue.query.filter_by(title='Checkout Redesign Epic').one()

    client.post('/issues/new', data={
        'project_id': sample_data['proj1'].id,
        'title': 'One-click payment story',
        'issue_type': 'story',
        'parent_id': epic.id,
    })
    story = Issue.query.filter_by(title='One-click payment story').one()
    assert story.parent_id == epic.id
    assert epic.child_progress['total'] == 1
    assert story.issue_key.encode() in client.get(f'/issues/{epic.issue_key}').data


def test_backlog_drag_reorder(client, sample_data):
    login(client, 'admin@test.dev')
    i1, i2 = sample_data['issue1'], sample_data['issue2']
    res = client.post('/sprints/backlog/reorder', json={'issue_ids': [i2.id, i1.id]})
    assert res.status_code == 200
    assert res.get_json()['updated'] == 2
    assert db.session.get(Issue, i2.id).backlog_order == 0
    assert db.session.get(Issue, i1.id).backlog_order == 1


def test_formal_approval_workflow(client, sample_data):
    issue = sample_data['issue1']
    login(client, 'dev@test.dev')
    req_res = client.post(f'/issues/{issue.issue_key}/approvals', data={
        'request_type': 'release_signoff',
        'summary': 'Ready for v2 sign-off',
    }, follow_redirects=True)
    assert req_res.status_code == 200
    ar = ApprovalRequest.query.filter_by(issue_id=issue.id).one()
    assert ar.status == 'pending'

    # Dev cannot self-approve by default
    assert client.post(f'/issues/{issue.issue_key}/approvals/{ar.id}/approve').status_code == 403
    client.post('/auth/logout')

    # Admin approves
    login(client, 'admin@test.dev')
    dec = client.post(f'/issues/{issue.issue_key}/approvals/{ar.id}/approve', data={'decision_note': 'LGTM'}, follow_redirects=True)
    assert dec.status_code == 200
    assert db.session.get(ApprovalRequest, ar.id).status == 'approved'


def test_admin_system_config_editor(client, sample_data):
    login(client, 'admin@test.dev')
    res = client.get('/admin/config')
    assert res.status_code == 200
    assert SystemConfigOption.query.count() >= 10

    client.post('/admin/config/add', data={
        'option_group': 'category',
        'label': 'Mobile Sync',
        'color': 'teal',
    })
    opt = SystemConfigOption.query.filter_by(option_group='category', key='mobile_sync').one()
    client.post(f'/admin/config/{opt.id}/update', data={'label': 'Mobile Offline Sync', 'color': 'blue', 'sort_order': 3})
    assert db.session.get(SystemConfigOption, opt.id).label == 'Mobile Offline Sync'
    client.post(f'/admin/config/{opt.id}/toggle')
    assert db.session.get(SystemConfigOption, opt.id).is_active is False


def test_backup_restore_and_bulk_archival(client, sample_data):
    login(client, 'admin@test.dev')
    page = client.get('/admin/data')
    assert page.status_code == 200

    # Export JSON backup (must NOT leak secrets)
    bak = client.get('/admin/data/backup.json')
    assert bak.status_code == 200
    data = json.loads(bak.data.decode('utf-8'))
    assert data['format'] == 'intellitrack-backup-v1'
    assert 'password_hash' not in json.dumps(data['users'])
    assert 'totp_secret' not in json.dumps(data['users'])

    # Restore metadata
    payload = json.dumps({
        'format': 'intellitrack-backup-v1',
        'labels': [{'name': 'restored-label', 'color': 'amber', 'project_id': None}],
        'config_options': [],
        'role_permissions': [],
    }).encode('utf-8')
    r_res = client.post('/admin/data/restore', data={
        'backup_file': (io.BytesIO(payload), 'backup.json'),
    }, content_type='multipart/form-data', follow_redirects=True)
    assert r_res.status_code == 200
    assert b'Restored 1 labels' in r_res.data

    # Bulk archive resolved issue older than 90 days
    old_issue = sample_data['issue2']
    old_issue.status = Issue.STATUS_RESOLVED
    old_issue.updated_at = datetime.now(timezone.utc).replace(tzinfo=None) - timedelta(days=120)
    db.session.commit()
    a_res = client.post('/admin/data/archive-old', data={'days': 90}, follow_redirects=True)
    assert a_res.status_code == 200
    assert b'Archived 1' in a_res.data
    assert db.session.get(Issue, old_issue.id).is_archived is True


def test_apm_monitoring_dashboard_and_api(client, sample_data):
    login(client, 'admin@test.dev')
    page = client.get('/admin/monitoring')
    assert page.status_code == 200
    assert b'APM &amp; System Monitoring' in page.data
    assert b'DB Ping' in page.data

    api = client.get('/api/v1/monitoring/metrics')
    assert api.status_code == 200
    payload = api.get_json()['data']
    assert payload['db_ok'] is True
    assert payload['requests_tracked'] >= 1
