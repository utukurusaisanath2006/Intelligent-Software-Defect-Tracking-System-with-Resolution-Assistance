"""docs/API_REFERENCE.md is generated from the code and must never fall behind it."""

import re

from scripts.generate_api_docs import OUTPUT, api_endpoints, render

REGENERATE = 'Run: python scripts/generate_api_docs.py'


def test_every_endpoint_has_a_description(app):
    missing = [f"{e['method']} {e['path']}" for e in api_endpoints(app) if not e['description']]

    assert not missing, f'Add a docstring to: {missing}'


def test_committed_reference_matches_the_code(app):
    assert OUTPUT.exists(), REGENERATE
    assert OUTPUT.read_text(encoding='utf-8').splitlines() == render(app).splitlines(), REGENERATE


def test_reference_is_right_that_every_endpoint_needs_a_sign_in(client, app):
    for endpoint in api_endpoints(app):
        path = re.sub(r'<int:\w+>', '1', endpoint['path'])
        path = re.sub(r'<\w+>', 'x', path)
        response = client.open(path, method=endpoint['method'])

        assert response.status_code in (302, 401), f"{endpoint['method']} {path}"
