from datetime import datetime

from bridges.calendar import (clean_calendar_title, parse_calendar_lines,
                              score_calendar_events, build_calendar_buckets,
                              _cal_signal)


def test_clean_calendar_title_strips_course_code_and_location():
    # The 1-3 uppercase letter pattern that catches "(On Campus)"-style tags
    # also catches short section codes like "(LA)" — that's intended, not a bug.
    title = "Corporate Finance (LA) - CFIAO1002U.LA_E26 - Lecture (On Campus)"
    assert clean_calendar_title(title) == "Corporate Finance - Lecture"


def test_clean_calendar_title_falls_back_to_original_when_empty_result():
    assert clean_calendar_title("   ") == "   ".strip()


def test_parse_calendar_lines_skips_hash_skip_and_short_lines():
    lines = [
        "#SKIP | Holidays",
        "2026-08-27 09:00 | 2026-08-27 10:00 | 0 | Work | Room 1 | Team sync",
        "not enough fields",
    ]
    events = parse_calendar_lines(lines)
    assert len(events) == 1
    assert events[0]["title"] == "Team sync"
    assert events[0]["cal"] == "Work"


def test_cal_signal_interview_beats_meeting():
    points, label = _cal_signal("Superday interview at the office")
    assert label == "interview"
    assert points == 45


def test_cal_signal_no_match():
    assert _cal_signal("Lunch with friends") == (0, "")


def test_score_calendar_events_one_off_beats_recurring_lecture():
    now = datetime(2026, 8, 27, 8, 0)
    events = [
        {"start": datetime(2026, 8, 28, 10, 0), "end": datetime(2026, 8, 28, 11, 0),
         "allday": False, "cal": "Work", "loc": "", "title": "Interview at the bank"},
        {"start": datetime(2026, 8, 28, 12, 0), "end": datetime(2026, 8, 28, 13, 0),
         "allday": False, "cal": "Calendar", "loc": "", "title": "CFIAO1002U Lecture"},
        {"start": datetime(2026, 9, 4, 12, 0), "end": datetime(2026, 9, 4, 13, 0),
         "allday": False, "cal": "Calendar", "loc": "", "title": "CFIAO1002U Lecture"},
        {"start": datetime(2026, 9, 11, 12, 0), "end": datetime(2026, 9, 11, 13, 0),
         "allday": False, "cal": "Calendar", "loc": "", "title": "CFIAO1002U Lecture"},
    ]
    scored = score_calendar_events(events, now)
    by_title = {e["title"]: e for e in scored}
    assert by_title["Interview at the bank"]["score"] > by_title["CFIAO1002U Lecture"]["score"]
    assert by_title["CFIAO1002U Lecture"]["routine"] is True
    assert by_title["Interview at the bank"]["routine"] is False


def test_build_calendar_buckets_groups_by_day_offset():
    now = datetime(2026, 8, 27, 8, 0)
    scored = [
        {"start": datetime(2026, 8, 27, 10, 0), "end": datetime(2026, 8, 27, 11, 0),
         "allday": False, "cal": "Work", "loc": "", "title": "Today thing", "score": 20,
         "marks": [], "routine": False, "deadline": False, "days_out": 0},
        {"start": datetime(2026, 9, 20, 10, 0), "end": datetime(2026, 9, 20, 11, 0),
         "allday": False, "cal": "Work", "loc": "", "title": "Later thing", "score": 10,
         "marks": [], "routine": False, "deadline": False, "days_out": 24},
    ]
    buckets, meta = build_calendar_buckets(scored, now)
    labels = {b["bucket"]: [i["title"] for i in b["items"]] for b in buckets}
    assert labels["today"] == ["Today thing"]
    assert labels["later"] == ["Later thing"]
