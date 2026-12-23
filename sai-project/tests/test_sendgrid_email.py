"""Email over the Twilio SendGrid API, and the reporter form without 'steps to reproduce'."""

import json
from unittest.mock import patch

from services.email_service import EmailService


class FakeResponse:
    def __init__(self, status=202):
        self.status = status

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False


def _live(app, key='SG.test-key'):
    app.config['MAIL_SUPPRESS_SEND'] = False
    app.config['SENDGRID_API_KEY'] = key
    app.config['MAIL_DEFAULT_SENDER'] = 'alerts@intellitrack.dev'


def test_sendgrid_request_is_built_correctly(app):
    _live(app)
    with app.app_context(), patch('services.email_service.urllib.request.urlopen',
                                  return_value=FakeResponse()) as call:
        ok, err = EmailService.send_email('dev@test.dev', 'Subject', 'Plain body', '<p>Html</p>')
    assert (ok, err) == (True, None)
    request = call.call_args[0][0]
    assert request.full_url == 'https://api.sendgrid.com/v3/mail/send'
    assert request.get_header('Authorization') == 'Bearer SG.test-key'
    payload = json.loads(request.data)
    assert payload['personalizations'] == [{'to': [{'email': 'dev@test.dev'}]}]
    assert payload['from'] == {'email': 'alerts@intellitrack.dev'}
    assert payload['subject'] == 'Subject'
    assert [c['type'] for c in payload['content']] == ['text/plain', 'text/html']


def test_sendgrid_failure_is_reported_not_raised(app):
    _live(app)
    with app.app_context(), patch('services.email_service.urllib.request.urlopen',
                                  side_effect=OSError('network down')):
        ok, err = EmailService.send_email('dev@test.dev', 'Subject', 'Body')
    assert ok is False
    assert 'network down' in err


def test_sendgrid_refusal_reason_is_included(app):
    import io
    import urllib.error
    _live(app)
    refusal = urllib.error.HTTPError('u', 403, 'Forbidden', {}, io.BytesIO(b'{"errors":[{"message":"sender not verified"}]}'))
    with app.app_context(), patch('services.email_service.urllib.request.urlopen', side_effect=refusal):
        ok, err = EmailService.send_email('dev@test.dev', 'Subject', 'Body')
    assert ok is False
    assert '403' in err and 'sender not verified' in err


def test_suppressed_mode_never_calls_sendgrid(app):
    app.config['MAIL_SUPPRESS_SEND'] = True
    app.config['SENDGRID_API_KEY'] = 'SG.test-key'
    with app.app_context(), patch('services.email_service.urllib.request.urlopen') as call:
        ok, _ = EmailService.send_email('dev@test.dev', 'Subject', 'Body')
    assert ok is True
    call.assert_not_called()


def test_without_api_key_smtp_path_is_still_used(app):
    _live(app, key=None)
    with app.app_context(), patch('services.email_service.smtplib.SMTP') as smtp:
        ok, _ = EmailService.send_email('dev@test.dev', 'Subject', 'Body')
    assert ok is True
    smtp.assert_called_once()


def test_report_form_has_no_steps_to_reproduce(client, sample_data):
    from tests.conftest import login
    login(client, 'reporter@test.dev')
    page = client.get('/issues/new').get_data(as_text=True)
    assert 'steps_to_reproduce' not in page
    assert 'Expected Result' not in page  # asked after the fix instead, see test_resolution_summary
