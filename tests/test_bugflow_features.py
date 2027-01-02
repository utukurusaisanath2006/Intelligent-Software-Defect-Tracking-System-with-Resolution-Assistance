"""End-to-end tests covering features 1 through 17."""

import hashlib
import hmac
import json
from datetime import date, timedelta

from extensions import db
from models.comment import Comment
from models.features import Label, OutgoingWebhook, RecentlyViewedIssue, SavedFilter, WebhookDelivery
from models.github_integration import GitHubIntegration, GitHubReference
from models.issue import Issue
from models.notification import Notification
from models.sprint import Sprint
from tests.conftest import login


def test_cicd_dashboard_rbac_and_repo_connect(client, sample_data):
    # Reporters are blocked
    login(client, 'reporter@test.dev')
    assert client.get('/cicd/').status_code == 403
    client.post('/auth/logout')

    # Developers have read access
    login(client, 'dev@test.dev')
    dev_res = client.get('/cicd/')
    assert dev_res.status_code == 200
    assert b'CI/CD &amp; Deploys' in dev_res.data
    assert b'CI &amp; Security Checks' in dev_res.data
    # Developers cannot add repos
    assert client.post('/cicd/integrations/new', data={
        'project_id': sample_data['proj1'].id,
        'repository_full_name': 'org/repo',
    }).status_code == 403
    client.post('/auth/logout')

    # Admins can connect, toggle, and disconnect a repo
    login(client, 'admin@test.dev')
    add_res = client.post('/cicd/integrations/new', data={
        'project_id': sample_data['proj1'].id,
        'repository_full_name': 'acme/intellitrack',
    }, follow_redirects=True)
    assert add_res.status_code == 200
    assert b'acme/intellitrack' in add_res.data
    ig = GitHubIntegration.query.filter_by(repository_full_name='acme/intellitrack').one()

    client.post(f'/cicd/integrations/{ig.id}/toggle')
    assert db.session.get(GitHubIntegration, ig.id).is_active is False

    client.post(f'/cicd/integrations/{ig.id}/delete')
    assert db.session.get(GitHubIntegration, ig.id) is None


def test_support_ticket_env_fields_archive_and_delete(client, sample_data):
    login(client, 'admin@test.dev')
    res = client.post('/issues/new', data={
        'project_id': sample_data['proj1'].id,
        'title': 'Customer billing export help',
        'description': 'Needs invoice download support',
        'issue_type': 'support_ticket',
        'browser': 'Chrome 131',
        'os_info': 'Windows 11',
        'app_version': 'v2.5.0',
        'due_date': (date.today() - timedelta(days=1)).isoformat(),
    }, follow_redirects=True)
    assert res.status_code == 200
    issue = Issue.query.filter_by(title='Customer billing export help').one()
    assert issue.issue_type == 'support_ticket'
    assert issue.browser == 'Chrome 131'
    assert issue.os_info == 'Windows 11'
    assert issue.app_version == 'v2.5.0'
    assert issue.deadline_status['state'] == 'overdue'

    # Archive hides from default list (flash message may mention key once, so check table title!)
    client.post(f'/issues/{issue.issue_key}/archive')
    assert issue.is_archived is True
    assert b'Customer billing export help' not in client.get('/issues/').data
    assert b'Customer billing export help' in client.get('/issues/?show_archived=1').data

    # Restore & admin delete (archives & closes while preserving append-only audit trail)
    client.post(f'/issues/{issue.issue_key}/restore')
    assert db.session.get(Issue, issue.id).is_archived is False
    client.post(f'/issues/{issue.issue_key}/delete')
    removed = db.session.get(Issue, issue.id)
    assert removed.is_archived is True
    assert removed.status == Issue.STATUS_CLOSED


def test_sprint_edit_remove_issue_and_pdf_export(client, sample_data):
    login(client, 'admin@test.dev')
    sprint = sample_data['sprint']
    res = client.post(f'/sprints/{sprint.id}/edit', data={
        'name': 'Sprint Updated',
        'goal': 'Ship v2 cleanly',
        'start_date': '2026-12-01',
        'end_date': '2026-12-15',
    }, follow_redirects=True)
    assert res.status_code == 200
    assert db.session.get(Sprint, sprint.id).name == 'Sprint Updated'

    pdf_res = client.get(f'/sprints/{sprint.id}/report.pdf')
    assert pdf_res.status_code == 200
    assert pdf_res.mimetype == 'application/pdf'
    assert pdf_res.data.startswith(b'%PDF-')

    issue = Issue.query.filter_by(sprint_id=sprint.id).first()
    assert issue is not None
    client.post(f'/sprints/{sprint.id}/remove-issue', data={'issue_id': issue.id})
    assert db.session.get(Issue, issue.id).sprint_id is None


def test_recently_viewed_saved_filters_and_labels(client, sample_data):
    login(client, 'dev@test.dev')
    issue = sample_data['issue1']
    client.get(f'/issues/{issue.issue_key}')
    assert RecentlyViewedIssue.query.filter_by(issue_id=issue.id).count() == 1

    # Save & delete filter
    client.post('/issues/filters/save', data={'name': 'My Critical', 'query_string': 'severity=critical'})
    sf = SavedFilter.query.filter_by(name='My Critical').one()
    assert b'My Critical' in client.get('/issues/').data
    client.post(f'/issues/filters/{sf.id}/delete')
    assert db.session.get(SavedFilter, sf.id) is None

    # Create/attach & detach label
    client.post(f'/issues/{issue.issue_key}/labels', data={'new_label_name': 'backend-bug', 'color': 'blue'})
    lbl = Label.query.filter_by(name='backend-bug').one()
    assert lbl in db.session.get(Issue, issue.id).labels
    assert issue.issue_key.encode() in client.get(f'/issues/?label_id={lbl.id}').data
    client.post(f'/issues/{issue.issue_key}/labels/{lbl.id}/remove')
    assert lbl not in db.session.get(Issue, issue.id).labels


def test_threaded_comments_edit_and_delete(client, sample_data):
    login(client, 'dev@test.dev')
    issue = sample_data['issue1']
    client.post(f'/issues/{issue.issue_key}/comment', data={'body': 'Parent note'})
    parent = Comment.query.filter_by(issue_id=issue.id, body='Parent note').one()

    client.post(f'/issues/{issue.issue_key}/comment', data={'body': 'Nested reply', 'parent_id': parent.id})
    reply = Comment.query.filter_by(parent_id=parent.id).one()
    assert reply.body == 'Nested reply'

    client.post(f'/issues/{issue.issue_key}/comments/{reply.id}/edit', data={'body': 'Edited reply'})
    assert db.session.get(Comment, reply.id).body == 'Edited reply'

    client.post(f'/issues/{issue.issue_key}/comments/{reply.id}/delete')
    deleted = db.session.get(Comment, reply.id)
    assert deleted.is_deleted is True
    assert deleted.display_body == '[Comment deleted]'


def test_merge_duplicate_issue(client, sample_data):
    login(client, 'admin@test.dev')
    target = sample_data['issue1']
    dup = sample_data['issue2']
    c = Comment(issue_id=dup.id, author_id=sample_data['dev'].id, body='Comment to migrate')
    db.session.add(c)
    db.session.commit()

    res = client.post(f'/issues/{dup.issue_key}/merge', data={'target_key': target.issue_key}, follow_redirects=True)
    assert res.status_code == 200
    assert db.session.get(Issue, dup.id).merged_into_id == target.id
    assert db.session.get(Issue, dup.id).status == Issue.STATUS_CLOSED
    assert db.session.get(Comment, c.id).issue_id == target.id


def test_release_readiness_and_analytics_pdf(client, sample_data):
    from models.release import Release

    login(client, 'admin@test.dev')
    rel = Release(name='v2.0', version='2.0.0', project_id=sample_data['proj1'].id)
    db.session.add(rel)
    db.session.flush()
    sample_data['issue1'].release_id = rel.id
    sample_data['issue1'].severity = Issue.SEV_CRITICAL
    sample_data['issue1'].status = Issue.STATUS_IN_PROGRESS
    db.session.commit()

    page = client.get(f'/releases/{rel.id}')
    assert page.status_code == 200
    assert b'Blocked' in page.data

    rel_pdf = client.get(f'/releases/{rel.id}/report.pdf')
    assert rel_pdf.status_code == 200
    assert rel_pdf.data.startswith(b'%PDF-')

    ana_page = client.get('/admin/analytics')
    assert ana_page.status_code == 200
    assert b'Avg First Response' in ana_page.data
    assert b'Defect Density' in ana_page.data

    ana_pdf = client.get('/admin/analytics/export/pdf')
    assert ana_pdf.status_code == 200
    assert ana_pdf.data.startswith(b'%PDF-')


def test_deadline_alerts_command(client, sample_data):
    login(client, 'admin@test.dev')
    issue = sample_data['issue1']
    issue.due_date = date.today() - timedelta(days=2)
    issue.status = Issue.STATUS_IN_PROGRESS
    issue.deadline_alert_sent_at = None
    db.session.commit()

    res = client.post('/cicd/deadlines/check', follow_redirects=True)
    assert res.status_code == 200
    assert b'1 overdue' in res.data
    assert Notification.query.filter(Notification.message.contains('OVERDUE')).count() >= 1


def test_github_webhook_auto_links_commit_and_pr(app, client, sample_data):
    app.config['GITHUB_WEBHOOK_SECRET'] = 'test-webhook-secret'
    ig = GitHubIntegration(
        project_id=sample_data['proj1'].id,
        repository_owner='acme',
        repository_name='core',
        repository_full_name='acme/core',
        repository_url='https://github.com/acme/core',
        is_active=True,
        connected_by=sample_data['admin'].id,
    )
    db.session.add(ig)
    db.session.commit()
    issue = sample_data['issue1']

    def _signed_post(event_type, delivery_id, payload):
        raw = json.dumps(payload).encode('utf-8')
        sig = 'sha256=' + hmac.new(b'test-webhook-secret', raw, hashlib.sha256).hexdigest()
        return client.post(
            '/webhooks/github',
            data=raw,
            content_type='application/json',
            headers={'X-GitHub-Event': event_type, 'X-GitHub-Delivery': delivery_id, 'X-Hub-Signature-256': sig},
        )

    push_res = _signed_post('push', 'deliv-push-1', {
        'ref': 'refs/heads/main',
        'repository': {'full_name': 'acme/core'},
        'commits': [{'id': 'abc1234567890', 'message': f'Fix {issue.issue_key} crash on login', 'url': 'https://github.com/acme/core/commit/abc1234'}],
    })
    assert push_res.status_code == 200
    assert issue.issue_key in push_res.get_json()['linked_issues']

    pr_res = _signed_post('pull_request', 'deliv-pr-1', {
        'action': 'opened',
        'number': 42,
        'repository': {'full_name': 'acme/core'},
        'pull_request': {
            'number': 42,
            'title': f'Resolve {issue.issue_key}',
            'state': 'open',
            'html_url': 'https://github.com/acme/core/pull/42',
            'head': {'ref': f'fix/{issue.issue_key}', 'sha': 'def5678'},
        },
    })
    assert pr_res.status_code == 200
    assert GitHubReference.query.filter_by(issue_id=issue.id).count() == 2


def test_outgoing_webhook_and_ssrf_guard(client, sample_data):
    login(client, 'admin@test.dev')
    # Loopback URL blocked
    bad_res = client.post('/cicd/webhooks/new', data={
        'name': 'Bad Hook',
        'target_url': 'http://127.0.0.1:8080/hook',
        'events': ['issue.created'],
    }, follow_redirects=True)
    assert b'loopback' in bad_res.data
    assert OutgoingWebhook.query.filter_by(name='Bad Hook').count() == 0

    # Valid external hook created and pinged (simulated in test mode)
    ok_res = client.post('/cicd/webhooks/new', data={
        'name': 'Team Bridge',
        'target_url': 'https://example.com/intellitrack-hook',
        'events': ['issue.created', 'issue.status_changed'],
    }, follow_redirects=True)
    assert ok_res.status_code == 200
    hook = OutgoingWebhook.query.filter_by(name='Team Bridge').one()
    client.post(f'/cicd/webhooks/{hook.id}/ping')
    assert WebhookDelivery.query.filter_by(webhook_id=hook.id, success=True).count() == 1


def test_extended_write_rest_api(client, sample_data):
    login(client, 'admin@test.dev')

    # Create, update, comment, label, archive issue via REST API
    create = client.post('/api/v1/issues', json={
        'project_id': sample_data['proj1'].id,
        'title': 'API created defect',
        'issue_type': 'support_ticket',
        'browser': 'Firefox 133',
    })
    assert create.status_code == 201
    key = create.get_json()['data']['issue_key']

    patch = client.patch(f'/api/v1/issues/{key}', json={'app_version': 'v3.0'})
    assert patch.status_code == 200
    assert patch.get_json()['data']['app_version'] == 'v3.0'

    comment = client.post(f'/api/v1/issues/{key}/comments', json={'body': 'First API comment'})
    assert comment.status_code == 201
    cid = comment.get_json()['data']['id']
    assert client.patch(f'/api/v1/issues/{key}/comments/{cid}', json={'body': 'Updated'}).status_code == 200
    assert client.delete(f'/api/v1/issues/{key}/comments/{cid}').status_code == 200

    lbl = client.post('/api/v1/labels', json={'name': 'api-tag', 'color': 'teal'})
    assert lbl.status_code == 201
    lid = lbl.get_json()['data']['id']
    assert client.post(f'/api/v1/issues/{key}/labels', json={'label_id': lid}).status_code == 200

    # Quality analytics endpoint
    qual = client.get('/api/v1/analytics/quality')
    assert qual.status_code == 200
    assert 'time_to_first_response' in qual.get_json()['data']
    assert 'defect_density' in qual.get_json()['data']

    # Sprints, Releases, Projects, Users endpoints
    assert client.get('/api/v1/projects').status_code == 200
    assert client.get('/api/v1/sprints').status_code == 200
    assert client.get('/api/v1/releases').status_code == 200
    assert client.get('/api/v1/users').status_code == 200

    # Archive via DELETE
    del_res = client.delete(f'/api/v1/issues/{key}')
    assert del_res.status_code == 200
    assert del_res.get_json()['archived'] is True


def test_cicd_github_http_error_messages(app, monkeypatch):
    import urllib.error
    import urllib.request
    from email.message import Message
    from services.cicd_service import clear_cache, fetch_github_actions_runs

    app.config['CICD_FETCH_IN_TESTS'] = True
    try:
        # HTTP 403 rate limit exhausted
        def _rate_limited(req, timeout=5):
            hdrs = Message()
            hdrs['X-RateLimit-Remaining'] = '0'
            raise urllib.error.HTTPError(req.full_url, 403, 'rate limit exceeded', hdrs, None)

        monkeypatch.setattr(urllib.request, 'urlopen', _rate_limited)
        clear_cache()
        res_403 = fetch_github_actions_runs('acme/intellitrack', force_refresh=True)
        assert res_403['available'] is False
        assert 'HTTP 403' in res_403['error']
        assert 'GITHUB_TOKEN' in res_403['error']

        # HTTP 401 invalid token
        def _unauth(req, timeout=5):
            raise urllib.error.HTTPError(req.full_url, 401, 'Unauthorized', Message(), None)

        monkeypatch.setattr(urllib.request, 'urlopen', _unauth)
        clear_cache()
        res_401 = fetch_github_actions_runs('acme/intellitrack', force_refresh=True)
        assert res_401['available'] is False
        assert 'HTTP 401' in res_401['error']

        # HTTP 404 repo not found
        def _not_found(req, timeout=5):
            raise urllib.error.HTTPError(req.full_url, 404, 'Not Found', Message(), None)

        monkeypatch.setattr(urllib.request, 'urlopen', _not_found)
        clear_cache()
        res_404 = fetch_github_actions_runs('acme/intellitrack', force_refresh=True)
        assert res_404['available'] is False
        assert 'HTTP 404' in res_404['error']
        assert 'Not Found' in res_404['error']
    finally:
        app.config['CICD_FETCH_IN_TESTS'] = False
        clear_cache()
