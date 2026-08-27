from bridges.applescript import parse_records, as_str


def test_parse_records_multiple_posts():
    raw = (
        "=== POST\n"
        "id: 1\n"
        "list: Personal\n"
        "due: 2026-09-01\n"
        "title: Renew passport\n"
        "=== POST\n"
        "id: 2\n"
        "list: Work\n"
        "due: \n"
        "title: Send report\n"
    )
    records = parse_records(raw)
    assert len(records) == 2
    assert records[0]["title"] == "Renew passport"
    assert records[1]["list"] == "Work"


def test_parse_records_multiline_body():
    raw = (
        "=== POST\n"
        "id: abc\n"
        "body: first line\n"
        "second line\n"
    )
    records = parse_records(raw)
    assert records[0]["body"] == "first line second line"


def test_parse_records_empty():
    assert parse_records("") == []
    assert parse_records(None) == []


def test_as_str_escapes_quotes_and_backslashes():
    assert as_str('He said "hi"') == '"He said \\"hi\\""'
    assert as_str("a\\b") == '"a\\\\b"'


def test_as_str_strips_newlines():
    assert as_str("line one\nline two") == '"line one line two"'
