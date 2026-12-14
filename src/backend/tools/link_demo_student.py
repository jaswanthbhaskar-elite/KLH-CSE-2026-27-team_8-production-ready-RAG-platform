"""
Prepare the LOCAL demo database: link the designated demo student account to one synthetic student record (the 71% attendance one).

    python tools/link_demo_student.py                       # uses alerts/demo_config.py (jaswanthbhaskar@klh.edu.in -> KLH-DEMO-008)
    python tools/link_demo_student.py --dry-run             # show what would change, write nothing
    python tools/link_demo_student.py --mark-existing-read  # also mark the record's old notifications read (history is kept)
    python tools/link_demo_student.py --email you@klh.edu.in --record KLH-DEMO-008

Never deletes anything. Close the running backend first if you can (SQLite is fine with it, but the page should be refreshed afterwards).
"""

import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import database  # noqa: E402
from alerts import demo_config, demo_setup  # noqa: E402


def main(argv=None) -> int:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--email", default=demo_config.DEMO_STUDENT_EMAIL)
    p.add_argument("--record", default=demo_config.DEMO_STUDENT_RECORD)
    p.add_argument("--dry-run", action="store_true")
    p.add_argument("--mark-existing-read", action="store_true")
    p.add_argument("--keep-other-links", action="store_true", help="do not unlink other records")
    a = p.parse_args(argv)
    database.init_db()
    r = demo_setup.apply_demo_link(a.email, a.record, dry_run=a.dry_run, mark_existing_read=a.mark_existing_read, unlink_others=not a.keep_other_links)
    print(f"Database: {database.get_db_path()}{'  (DRY RUN: nothing written)' if a.dry_run else ''}")
    if not r["ok"]:
        print("ERROR:", r["error"])
        return 1
    for line in r["actions"] or ["nothing to change"]:
        print(" -", line)
    att, n = r["attendance"], r["notifications"]
    print(f"Record {a.record}: {att['record']} (synthetic), attendance {att['attendance_pct']}% vs threshold {att['threshold_pct']}% -> {'below' if att['below_threshold'] else 'NOT below'}")
    print(f"Existing notifications for this record: {n['total']} ({n['unread']} unread, {n['attendance']} attendance); all kept.")
    print(f"Pending attendance suggestions for this record: {r['pending_suggestions']}" + ("" if r["pending_suggestions"] else "  (none: if one was already approved earlier, that notification already exists and no duplicate is created)"))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
