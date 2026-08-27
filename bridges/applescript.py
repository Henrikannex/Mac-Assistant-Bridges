"""Low-level helpers shared by every bridge: running AppleScript, quoting
strings into it safely, and parsing the "=== POST" record format the scripts
in this package write their output in."""

import re
import subprocess
import time


def run_applescript(script, timeout=30):
    """Run an AppleScript snippet via `osascript`. Returns (stdout, error).

    A hung Apple Event doesn't always die the moment you ask it to —
    `subprocess.run(timeout=...)` would otherwise keep waiting on the
    corpse. Here the process is killed and we move on regardless: a slow
    app should never be able to freeze the caller.
    """
    try:
        proc = subprocess.Popen(["osascript", "-e", script], stdout=subprocess.PIPE,
                                 stderr=subprocess.PIPE, text=True)
    except FileNotFoundError:
        return None, "osascript not found (requires macOS)"
    try:
        out, err = proc.communicate(timeout=timeout)
    except subprocess.TimeoutExpired:
        proc.kill()
        try:
            proc.communicate(timeout=5)
        except subprocess.TimeoutExpired:
            pass
        return None, f"timed out after {timeout}s — the app isn't responding"
    if proc.returncode != 0:
        return None, (err.strip() or "unknown error")[:300]
    return out.strip(), None


def ensure_app_running(name, wait=6.0):
    """Start an app in the background if it isn't running, and wait until it
    responds.

    AppleScript's own `tell application X to launch` answers "Application
    isn't running (-600)" when the app is closed — measured against
    Calendar.app. It's `open -ga` that actually starts it, and `-g` keeps
    it out of the foreground so a background lookup doesn't steal focus.
    """
    if subprocess.run(["pgrep", "-x", name], capture_output=True).returncode == 0:
        return True
    subprocess.run(["open", "-ga", name], capture_output=True)
    deadline = time.monotonic() + wait
    while time.monotonic() < deadline:
        if subprocess.run(["pgrep", "-x", name], capture_output=True).returncode == 0:
            time.sleep(0.4)  # give the scripting bridge a moment after launch
            return True
        time.sleep(0.3)
    return False


def as_str(s):
    """Quote a Python string safely into an AppleScript literal."""
    return '"' + str(s).replace("\\", "\\\\").replace('"', '\\"') \
                       .replace("\n", " ").replace("\r", " ") + '"'


ISO_DATE_HANDLER = '''
on isoDate(d)
	set y to (year of d) as integer
	set m to (month of d) as integer
	set dd to (day of d) as integer
	return (y as string) & "-" & (text -2 thru -1 of ("0" & m)) & "-" & (text -2 thru -1 of ("0" & dd))
end isoDate
'''

ISO_STAMP_HANDLER = '''
    on isoStamp(dt)
      set y to (year of dt) as integer
      set m to (month of dt) as integer
      set dd to (day of dt) as integer
      set hh to (hours of dt) as integer
      set mm to (minutes of dt) as integer
      return (y as string) & "-" & (text -2 thru -1 of ("0" & m)) & "-" & \
        (text -2 thru -1 of ("0" & dd)) & " " & (text -2 thru -1 of ("0" & hh)) & \
        ":" & (text -2 thru -1 of ("0" & mm))
    end isoStamp
'''

# AppleScript has no `lowercase` — this does A-Z -> a-z locally in the script
# so calendar names can be compared without an extra Apple Event round trip.
LOWER_HANDLER = '''
    on lower(s)
      set o to ""
      repeat with ch in (characters of s)
        set c to ch as string
        set n to (id of c)
        if n ≥ 65 and n ≤ 90 then set c to (character id (n + 32))
        set o to o & c
      end repeat
      return o
    end lower
'''


def parse_records(raw):
    """Parse the "=== POST" blocks the AppleScript snippets in this package
    print. Fields are written as "key: value"; the last field on a record may
    span multiple lines (used for email bodies)."""
    recs = []
    cur = None
    key = None
    for ln in (raw or "").splitlines():
        if ln.startswith("=== POST"):
            cur = {}
            recs.append(cur)
            key = None
            continue
        if cur is None:
            continue
        m = re.match(r"^(id|from|subj|date|read|flagged|body|list|name|due|title): (.*)$", ln)
        if m:
            key = m.group(1)
            cur[key] = m.group(2)
        elif key:
            cur[key] += " " + ln.strip()
    return recs
