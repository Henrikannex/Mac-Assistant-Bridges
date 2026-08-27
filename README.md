# Mac Assistant Bridges

Deterministic Python bridges to Mail.app, Calendar.app, and Reminders.app on
macOS, driven through AppleScript since none of the three expose a local
API. No dependencies beyond the Python standard library.

## Why AppleScript, and why it's slower than it looks

`osascript` is the only way to read a user's own Mail, Calendar and
Reminders data without going through a cloud API. It's also slow and
occasionally hangs on a single bad Apple Event, so every call in this
package goes through one `run_applescript` wrapper that kills a stuck
process on timeout rather than letting the caller hang with it.

Mail illustrates the real cost: fetching one property (sender, subject,
etc.) for 40 messages in bulk takes about 2.8 seconds; fetching the same 40
message bodies takes about 44.7 seconds. `scan_inbox` uses this
deliberately — every message gets its metadata, but a body is only fetched
for the ones that actually need one (new, unread, or flagged), capped at a
configurable limit.

## What's in here

- **`bridges/mail.py`** — recent-message listing, and a bulk scanner that
  separates cheap metadata from expensive bodies.
- **`bridges/calendar.py`** — the bigger piece: not just "list events" but a
  ranked, bucketed digest. A pure scoring function
  (`score_calendar_events`) assigns points from keyword signals (interview,
  deadline, exam, ...), calendar weight, and proximity in time, then
  collapses recurring lecture-style entries down to one line per day so a
  university timetable doesn't drown out the handful of events that are
  actually one-off. The scoring is a pure function of `(events, now)` —
  tests never touch Calendar.app.
- **`bridges/reminders.py`** — reads every list except one the bridge owns
  itself, and only ever writes to that owned list. It never edits a
  reminder it didn't create.
- **`bridges/applescript.py`** — the shared plumbing: running a script with
  a hard timeout, quoting a Python string safely into an AppleScript
  literal, and parsing the `=== POST` record format the scripts print.

## Usage

```
python3 cli.py mail --limit 20
python3 cli.py calendar --days 21
python3 cli.py reminders
```

Each function is also a plain importable Python function — `scan_inbox`,
`build_digest`, `scan_reminders`, etc. — for use inside a larger tool.

The calendar-weight and signal-keyword lists in `bridges/calendar.py`
(`CAL_WEIGHT`, `CAL_SIGNALS`, `CAL_MUTED`) are meant to be edited to your own
calendar names and priorities — they ship with generic placeholders, not
real ones.

## Permissions

The first run of each command will prompt macOS for Automation access to
the relevant app (System Settings → Privacy & Security → Automation). Until
that's granted, calls fail with a clear error rather than a silent hang.

## Tests

```
python3 -m pytest tests/
```

Coverage is the pure-logic parts: date parsing, record parsing, title
cleanup, and the calendar scoring/bucketing functions. The functions that
actually call `osascript` need a live macOS session with real Mail/Calendar/
Reminders data and aren't covered here.
