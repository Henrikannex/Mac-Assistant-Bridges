"""Read and write Reminders.app via AppleScript.

This bridge owns one list of its own (default name "Assistant" — change
`OWNED_LIST` to whatever you want) and treats every other list as read-only
context: it never edits reminders it didn't create itself.
"""

from .applescript import run_applescript, as_str, parse_records, ISO_DATE_HANDLER

OWNED_LIST = "Assistant"
PRIORITY = {"P1": 1, "P2": 5, "P3": 9}  # Reminders: 1=high, 5=medium, 9=low


def scan_reminders(exclude_list=OWNED_LIST):
    """All open reminders except the bridge's own list — reading that back
    as a source would turn the system into an echo chamber.

    Reminders answers slowly (~0.5s per field, measured on 270 reminders
    across lists), so the filtering happens inside the app with `whose
    completed is false`, and only the three fields actually needed are
    fetched.
    """
    script = ISO_DATE_HANDLER + f'''
tell application "Reminders"
	set out to ""
	repeat with l in lists
		set lname to name of l
		if lname is not {as_str(exclude_list)} then
			repeat with r in (reminders of l whose completed is false)
				try
					set dueStr to ""
					try
						set dueStr to my isoDate(due date of r)
					end try
					set out to out & "=== POST" & linefeed
					set out to out & "id: " & (id of r) & linefeed
					set out to out & "list: " & lname & linefeed
					set out to out & "due: " & dueStr & linefeed
					set out to out & "title: " & (name of r) & linefeed
				end try
			end repeat
		end if
	end repeat
	return out
end tell'''
    out, err = run_applescript(script, timeout=300)
    if err:
        return [], err
    items = []
    for r in parse_records(out):
        if not r.get("id"):
            continue
        items.append({"source": f"reminder:{r['id']}", "kind": "reminder",
                      "from": r.get("list", ""), "title": r.get("title", ""),
                      "deadline": r.get("due") or None, "received": "", "body": ""})
    return items, None


def create_reminder(title, priority="P3", deadline=None, body="", list_name=OWNED_LIST):
    """Create a reminder in the bridge's own list. Returns (id, error)."""
    due = ""
    if deadline:
        y, m, d = deadline.split("-")
        due = f'''
		set dd to current date
		set year of dd to {int(y)}
		set month of dd to {int(m)}
		set day of dd to {int(d)}
		set time of dd to 9 * hours
		set due date of r to dd'''
    script = f'''
tell application "Reminders"
	if not (exists list {as_str(list_name)}) then
		make new list with properties {{name:{as_str(list_name)}}}
	end if
	tell list {as_str(list_name)}
		set r to make new reminder with properties {{name:{as_str(title)}, body:{as_str(body)}, priority:{PRIORITY.get(priority, 5)}}}{due}
		return id of r
	end tell
end tell'''
    out, err = run_applescript(script, timeout=60)
    return (out or None), err


def complete_reminder(reminder_id):
    script = f'''
tell application "Reminders"
	set r to first reminder whose id is {as_str(reminder_id)}
	set completed of r to true
end tell'''
    return run_applescript(script, timeout=60)[1]


def delete_reminder(reminder_id):
    script = f'''
tell application "Reminders"
	delete (first reminder whose id is {as_str(reminder_id)})
end tell'''
    return run_applescript(script, timeout=60)[1]


def open_reminder_ids(exclude_list=OWNED_LIST):
    """IDs of every open reminder outside the bridge's own list. Used to
    detect completion: an ID disappearing from here means it was checked
    off (or deleted) in its own list."""
    script = f'''
tell application "Reminders"
	set out to ""
	repeat with l in lists
		if (name of l) is not {as_str(exclude_list)} then
			repeat with r in (reminders of l whose completed is false)
				try
					set out to out & (id of r) & linefeed
				end try
			end repeat
		end if
	end repeat
	return out
end tell'''
    out, err = run_applescript(script, timeout=300)
    if err:
        return None, err
    ids = {ln.strip() for ln in (out or "").splitlines() if ln.strip()}
    if not ids:
        # An empty set with no error is ambiguous: either there are truly no
        # open reminders outside the owned list, or AppleScript answered
        # empty because an inner `try` silently swallowed a per-reminder
        # error. A caller that treats "not in the list" as "checked off"
        # would mark every borrowed task as done and clean it up — so this
        # refuses to conclude either way.
        return None, "no open reminders read — refusing to conclude anything"
    return ids, None


def reminder_states(list_name=OWNED_LIST):
    """Read the bridge's own list back: {id: (completed, name)}."""
    script = f'''
tell application "Reminders"
	set out to ""
	if not (exists list {as_str(list_name)}) then return out
	repeat with r in reminders of list {as_str(list_name)}
		set out to out & (id of r) & "	" & (completed of r) & "	" & (name of r) & linefeed
	end repeat
	return out
end tell'''
    out, err = run_applescript(script, timeout=90)
    if err:
        return {}, err
    states = {}
    for ln in (out or "").splitlines():
        parts = ln.split("\t")
        if len(parts) >= 3:
            states[parts[0]] = (parts[1] == "true", "\t".join(parts[2:]))
    return states, None
