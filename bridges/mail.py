"""Read Mail.app's inbox via AppleScript: recent-messages metadata, and full
bodies for a chosen subset."""

import re
from datetime import date, timedelta

from .applescript import run_applescript, parse_records

MAIL_SEP = "␟"  # separator in Mail's bulk replies (never appears in real mail text)
BODY_CHARS = 1200    # how much of a body to pull per message


def mail_bulk(field, limit, timeout=120):
    """One property for the newest messages, fetched in bulk.

    Measured: metadata for 40 messages takes ~2.8s in bulk, while bodies for
    the same 40 take ~44.7s. That's why `scan_inbox` below only fetches
    metadata for everything and bodies for the subset that's actually new.
    The property has to be read directly off the reference — assigning the
    messages to a variable first makes Mail answer -1728.
    """
    script = f'''
set text item delimiters to "{MAIL_SEP}"
tell application "Mail"
	set n to count of messages of inbox
	if n > {limit} then set n to {limit}
	if n is 0 then return ""
	return ({field} of messages 1 thru n of inbox) as string
end tell'''
    out, err = run_applescript(script, timeout=timeout)
    if err:
        return None, err
    return (out or "").split(MAIL_SEP), None


def mail_bodies(indices, chars=BODY_CHARS):
    """Bodies for the chosen messages, keyed by Mail's own message ID rather
    than index — new mail arriving mid-run shifts indices, but not IDs."""
    idxlist = "{" + ", ".join(str(i) for i in indices) + "}"
    script = f'''
tell application "Mail"
	set out to ""
	repeat with idx in {idxlist}
		try
			set m to message idx of inbox
			set b to ""
			try
				set b to content of m
				if (count of characters of b) > {chars} then set b to text 1 thru {chars} of b
			end try
			set out to out & "=== POST" & linefeed
			set out to out & "id: " & (message id of m) & linefeed
			set out to out & "body: " & b & linefeed
		end try
	end repeat
	return out
end tell'''
    out, err = run_applescript(script, timeout=max(120, 3 * len(indices)))
    if err:
        return {}, err
    return {r["id"]: r.get("body", "") for r in parse_records(out) if r.get("id")}, None


MAIL_MONTHS = {m: i + 1 for i, m in enumerate(
    ["january", "february", "march", "april", "may", "june", "july",
     "august", "september", "october", "november", "december"])}


def parse_mail_date(raw):
    """Mail answers with localized date text (e.g. "Sunday, 23 August 2026
    at 13:03"). We only need the day, so numbers and a month name are pulled
    out of the string rather than parsed with a fixed format."""
    if not raw:
        return None
    low = raw.lower()
    month = next((v for k, v in MAIL_MONTHS.items() if k in low), None)
    nums = re.findall(r"\d+", low)
    if not month or len(nums) < 2:
        return None
    day = int(nums[0])
    year = next((int(n) for n in nums if len(n) == 4), None)
    if not year or not 1 <= day <= 31:
        return None
    try:
        return date(year, month, day)
    except ValueError:
        return None


def scan_inbox(days, limit=200, skip=(), body_limit=120):
    """Metadata for every message inside the window, bodies only for the
    ones not already in `skip`. Returns (items, error)."""
    fields = {}
    for name, field in (("id", "message id"), ("from", "sender"),
                        ("subj", "subject"), ("date", "date received"),
                        ("read", "read status"), ("flagged", "flagged status")):
        vals, err = mail_bulk(field, limit)
        if err:
            return [], err
        fields[name] = vals
    n = min(len(v) for v in fields.values()) if fields else 0
    cutoff = date.today() - timedelta(days=days)
    items, need_body = [], []
    for i in range(n):
        d = parse_mail_date(fields["date"][i])
        if d and d < cutoff:
            break  # the inbox is newest-first
        mid = fields["id"][i].strip()
        if not mid:
            continue
        it = {"source": f"mail:{mid}", "kind": "mail", "from": fields["from"][i].strip(),
              "title": fields["subj"][i].strip() or "(no subject)",
              "received": d.isoformat() if d else "",
              "read": fields["read"][i].strip() == "true",
              "flagged": fields["flagged"][i].strip() == "true", "body": ""}
        items.append(it)
        if it["source"] not in skip:
            need_body.append((i + 1, mid, it))
    # Unread and flagged first: when the body-fetch cap only covers part of
    # the window, it should be the unhandled messages that get a body, not
    # just the newest ones — today's newsletter usually outranks last
    # week's still-open request in raw recency, not in what matters.
    need_body.sort(key=lambda t: (t[2]["read"] and not t[2]["flagged"], t[0]))
    need_body = need_body[:body_limit]
    if need_body:
        bodies, err = mail_bodies(sorted(i for i, _, _ in need_body))
        if err:
            bodies = {}
        for it in items:
            b = bodies.get(it["source"].split(":", 1)[1])
            if b:
                it["body"] = re.sub(r"\s+", " ", b).strip()[:BODY_CHARS]
    return items, None


def recent_messages(limit=20):
    """Simple listing: date, sender, subject, unread marker — for the CLI."""
    script = f'''
    tell application "Mail"
      set c to count of messages of inbox
      if c is 0 then return ""
      if c > {limit} then set c to {limit}
      set out to ""
      repeat with i from 1 to c
        set m to message i of inbox
        set flag to ""
        if read status of m is false then set flag to "* "
        set out to out & flag & (date received of m as string) & " | " & (sender of m) & " | " & (subject of m) & linefeed
      end repeat
      return out
    end tell'''
    return run_applescript(script)
