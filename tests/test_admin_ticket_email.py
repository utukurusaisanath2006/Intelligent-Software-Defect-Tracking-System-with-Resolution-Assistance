"""Admins are emailed when a ticket is raised, with who it was assigned to."""

from unittest.mock import patch

from services.email_service import EmailService
from tests.conftest import login


def _raise(client, sample_data, severity, title='Checkout page crashes with a null pointer exception',
           description='Production outage on the payment page.'):
    login(client, 'reporter@test.dev')
    return client.post('/issues/new', data={
        'project_id': sample_data['proj1'].id,
        'title': title, 'description': description,
        'issue_type': 'bug', 'severity': severity, 'priority': 'high',
    }, follow_redirects=True)


def test_admin_and_developer_are_emailed_for_an_assigned_ticket(client, sample_data):
    EmailService.outbox.clear()
    _raise(client, sample_data, 'critical')
    dev = sample_data['dev']
    to_admin = [m for m in EmailService.outbox if m['to'] == sample_data['admin'].email]
    to_dev = [m for m in EmailService.outbox if m['to'] == dev.email]
    assert any('New ticket' in m['subject'] and f'Assigned to: {dev.full_name}' in m['body_text'] for m in to_admin)
    assert any('Assigned' in m['subject'] for m in to_dev)


def test_admin_email_says_when_nobody_is_assigned(client, sample_data):
    EmailService.outbox.clear()
    _raise(client, sample_data, 'minor', 'Footer link colour is slightly off', 'The privacy link is grey, not blue.')
    to_admin = [m for m in EmailService.outbox if m['to'] == sample_data['admin'].email]
    assert any('Assigned to: nobody yet' in m['body_text'] for m in to_admin)


def test_demo_addresses_are_never_emailed_for_real(app):
    app.config['MAIL_SUPPRESS_SEND'] = False
    app.config['SENDGRID_API_KEY'] = 'SG.test-key'
    with app.app_context(), patch('services.email_service.urllib.request.urlopen') as call:
        ok, _ = EmailService.send_email('reporter@intellitrack.dev', 'Subject', 'Body')
    assert ok is True
    call.assert_not_called()
