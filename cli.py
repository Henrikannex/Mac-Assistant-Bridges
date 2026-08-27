#!/usr/bin/env python3
"""CLI entry point: `python3 cli.py mail|calendar|reminders`."""

import argparse
import sys

from bridges.mail import recent_messages
from bridges.calendar import build_digest
from bridges.reminders import scan_reminders


def cmd_mail(args):
    out, err = recent_messages(args.limit)
    if err:
        print(f"ERROR: {err}", file=sys.stderr)
        print("Grant Terminal automation access to Mail: "
              "System Settings -> Privacy & Security -> Automation.", file=sys.stderr)
        return 1
    print(out if out else "(empty)")
    return 0


def cmd_calendar(args):
    buckets, meta, err = build_digest(args.days)
    if err:
        print(f"ERROR: {err}", file=sys.stderr)
        print("Grant Terminal automation access to Calendar: "
              "System Settings -> Privacy & Security -> Automation.", file=sys.stderr)
        return 1
    for b in buckets:
        if not b["items"]:
            continue
        print(f"\n{b['label']}")
        for it in b["items"]:
            marks = f" [{', '.join(it['marks'])}]" if it["marks"] else ""
            print(f"  {it['day']} {it['time']:>8}  {it['title']}{marks}")
    if meta["skipped_calendars"]:
        print(f"\n(skipped: {', '.join(meta['skipped_calendars'])})")
    return 0


def cmd_reminders(args):
    items, err = scan_reminders()
    if err:
        print(f"ERROR: {err}", file=sys.stderr)
        return 1
    for it in items:
        due = f" | due: {it['deadline']}" if it["deadline"] else ""
        print(f"{it['from']} | {it['title']}{due}")
    return 0


def main():
    p = argparse.ArgumentParser(description=__doc__)
    sub = p.add_subparsers(dest="cmd", required=True)

    m = sub.add_parser("mail", help="list recent inbox messages")
    m.add_argument("--limit", type=int, default=20)
    m.set_defaults(fn=cmd_mail)

    c = sub.add_parser("calendar", help="ranked, bucketed calendar digest")
    c.add_argument("--days", type=int, default=21)
    c.set_defaults(fn=cmd_calendar)

    r = sub.add_parser("reminders", help="open reminders across all lists")
    r.set_defaults(fn=cmd_reminders)

    args = p.parse_args()
    sys.exit(args.fn(args))


if __name__ == "__main__":
    main()
