"""An admin can delete a sprint; its issues survive and go back to the backlog."""

import pytest

from extensions import db
from models.issue import Issue
from models.sprint import Sprint


def sign_in(client, email):
    client.post('/auth/login', data={'email': email, 'password': 'secret123'})


def test_admin_deletes_sprint_and_its_issues_return_to_the_backlog(client, sample_data):
    sprint_id = sample_data['sprint'].id
    issue_ids = [i.id for i in Issue.query.filter_by(sprint_id=sprint_id)]
    assert issue_ids
    sign_in(client, 'admin@test.dev')

    response = client.post(f'/sprints/{sprint_id}/delete', follow_redirects=True)

    assert response.status_code == 200
    assert b'was deleted' in response.data
    assert db.session.get(Sprint, sprint_id) is None
    for issue_id in issue_ids:
        assert db.session.get(Issue, issue_id).sprint_id is None


@pytest.mark.parametrize('email', ['dev@test.dev', 'reporter@test.dev'])
def test_only_admins_can_delete(client, sample_data, email):
    sprint_id = sample_data['sprint'].id
    sign_in(client, email)

    assert client.post(f'/sprints/{sprint_id}/delete').status_code == 403
    assert db.session.get(Sprint, sprint_id) is not None


@pytest.mark.parametrize('email, shown', [('admin@test.dev', True), ('dev@test.dev', False)])
def test_delete_button_is_shown_to_admins_only(client, sample_data, email, shown):
    sprint_id = sample_data['sprint'].id
    sign_in(client, email)

    page = client.get(f'/sprints/{sprint_id}').data

    assert (f'/sprints/{sprint_id}/delete'.encode() in page) is shown
