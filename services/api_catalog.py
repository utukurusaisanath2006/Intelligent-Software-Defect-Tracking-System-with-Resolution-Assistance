"""The REST endpoints under /api/v1, read from the app's own routes and docstrings."""

import inspect

PREFIX = '/api/v1'


def api_endpoints(app):
    """One entry per method and path, sorted by path."""
    endpoints = []
    for rule in app.url_map.iter_rules():
        if not rule.rule.startswith(PREFIX):
            continue
        description = inspect.getdoc(app.view_functions[rule.endpoint]) or ''
        for method in sorted(rule.methods - {'HEAD', 'OPTIONS'}):
            endpoints.append({'method': method, 'path': rule.rule, 'description': description.strip()})
    return sorted(endpoints, key=lambda e: (e['path'], e['method']))


def group_of(path):
    """The area an endpoint belongs to, such as 'Issues' or 'Analytics'."""
    return path[len(PREFIX):].strip('/').split('/')[0].replace('-', ' ').title()
