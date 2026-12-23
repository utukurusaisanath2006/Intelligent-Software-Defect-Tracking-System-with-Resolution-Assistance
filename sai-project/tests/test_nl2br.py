"""The nl2br filter used for issue descriptions and comments."""


def test_nl2br_turns_line_breaks_into_br(app):
    nl2br = app.jinja_env.filters['nl2br']
    assert str(nl2br('line one\nline two\r\nline three')) == 'line one<br>line two<br>line three'


def test_nl2br_escapes_user_text(app):
    nl2br = app.jinja_env.filters['nl2br']
    assert str(nl2br('<script>alert(1)</script>\nok')) == '&lt;script&gt;alert(1)&lt;/script&gt;<br>ok'


def test_nl2br_empty_value(app):
    nl2br = app.jinja_env.filters['nl2br']
    assert nl2br('') == ''
    assert nl2br(None) == ''
