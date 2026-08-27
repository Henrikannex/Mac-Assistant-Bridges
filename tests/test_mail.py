from datetime import date

from bridges.mail import parse_mail_date


def test_parse_mail_date_basic():
    assert parse_mail_date("Sunday, 23 August 2026 at 13:03") == date(2026, 8, 23)


def test_parse_mail_date_norwegian_month_not_matched():
    # This parser only knows English month names by design (see MAIL_MONTHS);
    # a non-English date string should fail closed, not guess. "mars" is
    # picked deliberately since it isn't a substring of any English month
    # name (unlike e.g. Norwegian "august", which is spelled identically).
    assert parse_mail_date("søndag 23. mars 2026 kl. 13.03") is None


def test_parse_mail_date_empty():
    assert parse_mail_date("") is None
    assert parse_mail_date(None) is None


def test_parse_mail_date_missing_year():
    assert parse_mail_date("23 August at 13:03") is None
