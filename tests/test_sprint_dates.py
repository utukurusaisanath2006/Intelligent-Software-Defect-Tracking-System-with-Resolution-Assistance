"""A sprint cannot end before it starts."""

import pytest

from models.sprint import Sprint


def create(client, sample_data, start, end):
    client.post('/auth/login', data={'email': 'admin@test.dev', 'password': 'secret123'})
    return client.post('/sprints/new', data={
        'project_id': sample_data['proj1'].id, 'name': 'Dated', 'start_date': start, 'end_date': end,
    }, follow_redirects=True)


def test_end_before_start_is_rejected(client, sample_data):
    response = create(client, sample_data, '2026-12-31', '2026-12-17')

    assert response.status_code == 200
    assert b'End date cannot be before the start date.' in response.data
    assert Sprint.query.filter_by(name='Dated').count() == 0


def test_unreadable_date_is_rejected_without_a_server_error(client, sample_data):
    response = create(client, sample_data, 'tomorrow', '2026-12-17')

    assert response.status_code == 200
    assert b'Enter valid sprint dates.' in response.data
    assert Sprint.query.filter_by(name='Dated').count() == 0


@pytest.mark.parametrize('start, end', [
    ('2026-12-17', '2026-12-31'),
    ('2026-12-17', '2026-12-17'),
    ('2026-12-17', ''),
    ('', ''),
])
def test_sensible_dates_are_accepted(client, sample_data, start, end):
    create(client, sample_data, start, end)

    assert Sprint.query.filter_by(name='Dated').count() == 1
