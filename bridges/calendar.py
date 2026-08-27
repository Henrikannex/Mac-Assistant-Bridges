"""Read Calendar.app via AppleScript and turn the raw events into a ranked,
bucketed digest instead of a flat list.

Reads Calendar.app, not Outlook: "New Outlook" exposes zero accounts and zero
events over AppleScript (measured). An Outlook calendar reaches this bridge
by being added as an account under System Settings -> Internet Accounts.
"""

import re
import time
import subprocess
from datetime import timedelta

from .applescript import (run_applescript, ensure_app_running,
                          ISO_STAMP_HANDLER, LOWER_HANDLER, ISO_DATE_HANDLER,
                          as_str, parse_records)

CAL_DAYS = 21
CAL_MAX_WEEK = 7      # lines in "this week" before the rest is just counted
CAL_MAX_LATER = 5     # lines in "later" before the rest is just counted

# Calendars that never reach the digest. Sleep-tracking and Siri-suggested
# calendars are machine-generated; holidays and birthdays are all-day noise
# that would otherwise fill every single day without saying anything about
# what's actually on. Matched as a substring against the lowercased calendar
# name — and the filter runs inside the AppleScript itself, since it's
# exactly the subscribed calendars that are slow to query.
CAL_MUTED = ("sleep", "siri", "suggest", "birthday", "holiday", "anniversary")

# Weight per calendar. Household/family calendars aren't hidden — a busy
# afternoon is still busy — but they should never outrank work and studies.
# Replace the keys with your own calendar names; this is matched as a
# substring against the lowercased name.
CAL_WEIGHT = {"work": 12, "calendar": 9, "personal": 7, "family": 3}
CAL_WEIGHT_DEFAULT = 5

# One signal per event: the strongest matching rule decides the score. Words
# aren't counted individually — "interview about the application deadline"
# is one thing, not two.
CAL_SIGNALS = [
    (45, "interview", r"interview|superday|assessment ?cent|case ?interview|"
                      r"second round|first round|final round|recruiting"),
    (32, "deadline", r"deadline|due date|submission|hand[- ]?in"),
    (28, "exam", r"\bexam\b|final exam|midterm|oral exam"),
    (24, "term start", r"orientation|semester start|term start|welcome week"),
    (22, "application", r"application|\bcv\b|admission|registration|enrolment"),
    (20, "meeting", r"meeting|1:1|1-on-1|check-?in|coffee ?chat|\bcall\b|"
                    r"follow-?up|gathering"),
    (16, "event", r"info session|career day|career fair|networking|mingling|"
                  r"conference|workshop|case ?competition|alumni|\bfair\b"),
    (12, "travel", r"\bflight\b|departure|check-?in|hotel|boarding"),
]
CAL_SIGNALS = [(p, lab, re.compile(rx, re.I)) for p, lab, rx in CAL_SIGNALS]

# Recurring class/lecture entries: collapsed to one line per day rather than
# filling the digest. Course codes like "CFIAO1002U.LA_E26" are the most
# reliable marker — adjust the pattern to your own institution's format.
CAL_LECTURE = re.compile(r"lecture|exercise|seminar|class\b|lab\b|colloquium", re.I)
CAL_COURSE_CODE = re.compile(r"\b[A-Z]{2,}[-_]?[A-Z]{2,}\d{3,}[A-Z]?(?:\.[A-Z0-9_]+)?\b")
CAL_PROTECTED = 20  # a signal score at or above this is never collapsed as routine

CAL_WEEKDAYS = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"]


def _calendar_script(days):
    """The AppleScript this bridge queries. Three choices, all about speed:

    1. `tell calendar <name>` per calendar, not `repeat with c in calendars`.
       Measured: looping over calendar references timed out at 90s; looking
       calendars up by name got the same data in under 20.
    2. Muted calendars are skipped here, not in Python. A large subscribed
       holiday calendar alone costs several seconds to filter, and it should
       never be shown regardless.
    3. One `try` per event. A single entry with no end date shouldn't take
       the rest of that calendar down with it.

    Output is one line per event — "start | end | allday | calendar |
    location | title" — plus one "#SKIP | name" line per calendar that was
    skipped, so the caller can show what was actually left out.
    """
    skip = " or ".join('nl contains "%s"' % m for m in CAL_MUTED)
    return ISO_STAMP_HANDLER + LOWER_HANDLER + ('''
    tell application "Calendar"
      set d1 to (current date) - (12 * hours)
      set d2 to (current date) + (%d * days)
      set out to ""
      set cnames to name of every calendar
      repeat with k from 1 to count of cnames
        set nm to (item k of cnames) as string
        set nl to my lower(nm)
        if %s then
          set out to out & "#SKIP | " & nm & linefeed
        else
          try
            tell calendar nm
              set es to (every event whose start date ≥ d1 and start date ≤ d2)
              repeat with i from 1 to count of es
                set e to item i of es
                try
                  set ad to "0"
                  try
                    if allday event of e then set ad to "1"
                  end try
                  set lo to ""
                  try
                    set l2 to location of e
                    if l2 is not missing value and (l2 as string) is not "" then \
                      set lo to paragraph 1 of (l2 as string)
                  end try
                  set sm to ""
                  try
                    if (summary of e) is not missing value and (summary of e) as string is not "" then \
                      set sm to paragraph 1 of ((summary of e) as string)
                  end try
                  set out to out & my isoStamp(start date of e) & " | " & \
                    my isoStamp(end date of e) & " | " & ad & " | " & nm & " | " & \
                    lo & " | " & sm & linefeed
                end try
              end repeat
            end tell
          end try
        end if
      end repeat
      return out
    end tell''' % (days, skip))


def fetch_calendar_lines(days=CAL_DAYS):
    """Raw lines from Calendar.app. Returns (lines, error).

    If Calendar.app isn't running, macOS answers "Application isn't running
    (-600)" on the first query. It's then started and the query retried once
    — not more; an app that refuses to start shouldn't hold the caller up.
    AppleScript's own `launch` does NOT help here: it answers -600 itself
    even when the app is closed. See `ensure_app_running`.
    """
    script = _calendar_script(days)
    out, err = run_applescript(script, timeout=180)
    if err and "-600" in err and ensure_app_running("Calendar"):
        out, err = run_applescript(script, timeout=180)
    if err:
        return None, err
    return [ln for ln in (out or "").splitlines() if ln.strip()], None


def parse_calendar_lines(lines):
    """Lines -> dicts. The title comes last and keeps its own pipe characters."""
    from datetime import datetime
    events = []
    for ln in lines:
        if ln.startswith("#SKIP"):
            continue
        parts = ln.split(" | ", 5)
        if len(parts) < 6:
            continue
        start, end, allday, cal, loc, title = (p.strip() for p in parts)
        try:
            t0 = datetime.strptime(start, "%Y-%m-%d %H:%M")
            t1 = datetime.strptime(end, "%Y-%m-%d %H:%M")
        except ValueError:
            continue
        if not title:
            continue
        events.append({"start": t0, "end": max(t0, t1), "allday": allday == "1",
                       "cal": cal, "loc": loc, "title": title})
    return events


def skipped_calendars(lines):
    """The calendars the AppleScript skipped — measured, not assumed."""
    return sorted({ln.split(" | ", 1)[1].strip() for ln in lines
                   if ln.startswith("#SKIP | ")})


def _cal_muted(name):
    low = name.lower()
    return any(m in low for m in CAL_MUTED)


def _cal_weight(name):
    low = name.lower()
    for key, w in CAL_WEIGHT.items():
        if key in low:
            return w
    return CAL_WEIGHT_DEFAULT


def _cal_signal(title):
    """Strongest match wins. Returns (points, label); (0, "") for no match."""
    for points, label, rx in CAL_SIGNALS:
        if rx.search(title):
            return points, label
    return 0, ""


def clean_calendar_title(title):
    """A timetable entry is titled "Corporate Finance (LA) -
    CFIAO1002U.LA_E26 - Lecture (On Campus)". The course code, section code,
    and location parenthetical say nothing in a digest line, so they're
    washed out before display. Scoring still sees the original title — the
    course code is exactly what reveals it's a timetable entry."""
    t = CAL_COURSE_CODE.sub("", title)
    t = re.sub(r"\((?:on campus|online|hybrid|zoom|[A-Z]{1,3})\)", "", t, flags=re.I)
    t = re.sub(r"\s*[-–]\s*[-–]\s*", " - ", t)
    t = re.sub(r"\s{2,}", " ", t).strip(" -–·,.")
    return t or title.strip()


def _cal_norm(title):
    """Normalized title for repeat-counting: course codes, numbers and
    room numbers vary week to week, the rest is the same lecture."""
    t = CAL_COURSE_CODE.sub(" ", title.lower())
    t = re.sub(r"[0-9]+", " ", t)
    return re.sub(r"[^a-z ]+", " ", t).strip()


def score_calendar_events(events, now):
    """Rank and label the events. A pure function of (events, now): same
    input gives the same outcome, so tests never have to touch Calendar.app.

    "Important" here means career-first: interview and deadline beat
    everything, then exam, then application/meeting/event; calendar weight
    breaks remaining ties. An event that appears only once in the window is
    almost always a real appointment and gets a boost; one that recurs three
    times or more is a timetable entry and gets pulled down. Proximity in
    time breaks equal scores.

    This needs to be more than "next ten" because a university timetable can
    easily contribute more recurring lecture entries than one-off events in
    a three-week window — a flat list would just be a class schedule.
    """
    repeats = {}
    for e in events:
        key = (_cal_norm(e["title"]), e["cal"])
        repeats[key] = repeats.get(key, 0) + 1

    today = now.date()
    scored = []
    for e in events:
        if _cal_muted(e["cal"]):
            continue
        if e["allday"]:
            if e["start"].date() < today:
                continue
        elif e["end"] < now:
            continue

        points, label = _cal_signal(e["title"])
        count = repeats[(_cal_norm(e["title"]), e["cal"])]
        routine = (points < CAL_PROTECTED and
                   (count >= 3 or bool(CAL_LECTURE.search(e["title"]))
                    or bool(CAL_COURSE_CODE.search(e["title"]))))

        days_out = (e["start"].date() - today).days
        nearness = 10 if days_out <= 0 else (7 if days_out == 1 else
                                             (4 if days_out <= 7 else 0))
        score = points + _cal_weight(e["cal"]) + nearness
        marks = [label] if label else []
        if count == 1 and not routine:
            score += 8
            marks.append("one-off")
        if routine:
            score -= 25
        if e["allday"] and label == "deadline":
            score += 5

        scored.append(dict(e, score=score, marks=marks, routine=routine,
                           deadline=label == "deadline", days_out=days_out))
    return scored


def _cal_item(e):
    d = e["start"]
    return {"kind": "routine" if e["routine"] else "event",
            "date": d.strftime("%Y-%m-%d"),
            "day": f"{CAL_WEEKDAYS[d.weekday()]} {d.strftime('%d %b')}",
            "time": "all-day" if e["allday"] else d.strftime("%H:%M"),
            "end": "" if e["allday"] else e["end"].strftime("%H:%M"),
            "title": clean_calendar_title(e["title"]),
            "cal": e["cal"], "loc": e["loc"],
            "score": e["score"], "marks": e["marks"], "deadline": e["deadline"],
            "count": 1, "detail": ""}


def collapse_routine(events):
    """Four lectures on Thursday become one line. Returns (lines, how many
    events the merge removed)."""
    per_day = {}
    for e in events:
        per_day.setdefault(e["start"].date(), []).append(e)
    rows, saved = [], 0
    for _, group in sorted(per_day.items()):
        group.sort(key=lambda x: x["start"])
        item = _cal_item(group[0])
        if len(group) == 1:
            rows.append(item)
            continue
        last = max(x["end"] for x in group)
        names = []
        for x in group:
            n = clean_calendar_title(x["title"])
            n = re.sub(r"\s*[-–]\s*(?:lecture|exercise|seminar|intro)\b.*$",
                       "", n, flags=re.I).strip()
            if n and n not in names:
                names.append(n)
        item.update({"title": f"Classes · {len(group)} sessions",
                     "time": group[0]["start"].strftime("%H:%M"),
                     "end": last.strftime("%H:%M"),
                     "score": max(x["score"] for x in group),
                     "marks": ["timetable"], "count": len(group),
                     "detail": ", ".join(names[:3]) + ("…" if len(names) > 3 else "")})
        rows.append(item)
        saved += len(group) - 1
    return rows, saved


def summarise_routine(events):
    """The whole rest-of-the-window timetable on one line. The alternative —
    dropping it entirely — would make the digest look empty during a week
    that's actually full of lectures."""
    if not events:
        return None
    first, last = min(e["start"] for e in events), max(e["start"] for e in events)
    subjects = []
    for e in sorted(events, key=lambda x: x["start"]):
        n = clean_calendar_title(e["title"])
        n = re.sub(r"\s*[-–]\s*(?:lecture|exercise|seminar|intro)\b.*$",
                   "", n, flags=re.I).strip()
        if n and n not in subjects:
            subjects.append(n)
    return {"kind": "summary", "date": first.strftime("%Y-%m-%d"),
            "day": f"{CAL_WEEKDAYS[first.weekday()]} {first.strftime('%d %b')}",
            "time": "", "end": "", "count": len(events),
            "title": f"Classes · {len(events)} sessions",
            "detail": f"{first.strftime('%d %b')}–{last.strftime('%d %b')} · "
                      + ", ".join(subjects[:4]) + ("…" if len(subjects) > 4 else ""),
            "cal": events[0]["cal"], "loc": "", "score": -1,
            "marks": ["timetable"], "deadline": False}


def build_calendar_buckets(scored, now):
    """Four buckets instead of one flat list. "Today" and "tomorrow" stay
    chronological — order matters within a day. "This week" and "later" are
    ranked by importance and cut, since only the top of those is useful."""
    today = now.date()
    week_end = today + timedelta(days=6 - today.weekday())
    order = [("today", "Today"), ("tomorrow", "Tomorrow"),
             ("week", "This week"), ("later", "Later")]
    room = {k: [] for k, _ in order}
    for e in scored:
        d = e["start"].date()
        if d <= today:
            room["today"].append(e)
        elif e["days_out"] == 1:
            room["tomorrow"].append(e)
        elif d <= week_end:
            room["week"].append(e)
        else:
            room["later"].append(e)

    collapsed, dropped_later = 0, 0
    out = []
    summary = None
    for key, label in order:
        group = room[key]
        routine = [e for e in group if e["routine"]]
        normal = [e for e in group if not e["routine"]]
        if key == "later":
            # The timetable three weeks out isn't something you act on
            # today, but it shouldn't vanish silently either: it becomes
            # one summary line.
            dropped_later = len(routine)
            summary = summarise_routine(routine)
            routine = []
        rrows, saved = collapse_routine(routine)
        collapsed += saved
        items = [_cal_item(e) for e in normal] + rrows
        if key == "later" and summary:
            items.append(summary)
        if key in ("today", "tomorrow"):
            items.sort(key=lambda x: ("0" if x["time"] == "all-day" else x["time"]))
        else:
            items.sort(key=lambda x: (x["kind"] == "summary", -x["score"],
                                      x["date"], x["time"]))
            cut = CAL_MAX_WEEK if key == "week" else CAL_MAX_LATER + 1
            items = items[:cut]
        out.append({"bucket": key, "label": label, "items": items})
    return out, {"collapsed": collapsed, "dropped_later": dropped_later}


def build_digest(days=CAL_DAYS, now=None):
    """End-to-end: fetch, score, bucket. Returns (buckets, meta, error)."""
    from datetime import datetime
    now = now or datetime.now()
    lines, err = fetch_calendar_lines(days)
    if err:
        return None, None, err
    events = parse_calendar_lines(lines)
    scored = score_calendar_events(events, now)
    buckets, meta = build_calendar_buckets(scored, now)
    meta["skipped_calendars"] = skipped_calendars(lines)
    return buckets, meta, None


def context_events(days=14):
    """A lighter query used as prioritization context elsewhere (e.g. by a
    task-scoring system): just date and title, no scoring. The calendar
    never creates tasks on its own — this is read-only context."""
    subprocess.run(["open", "-g", "-a", "Calendar"], check=False, capture_output=True)
    script = ISO_DATE_HANDLER + f'''
tell application "Calendar"
	set startDate to current date
	set endDate to startDate + ({days} * days)
	set out to ""
	repeat with c in calendars
		try
			repeat with e in (every event of c whose start date ≥ startDate and start date ≤ endDate)
				set out to out & "=== POST" & linefeed
				set out to out & "date: " & my isoDate(start date of e) & linefeed
				set out to out & "title: " & (summary of e) & linefeed
			end repeat
		end try
	end repeat
	return out
end tell'''
    out, err = run_applescript(script, timeout=90)
    if err:
        return [], err
    return [{"date": r.get("date", ""), "title": r.get("title", "")}
            for r in parse_records(out) if r.get("title")], None
