"""Export only validated aggregate samples, independently of other dashboard data."""
from __future__ import annotations

import argparse
from datetime import datetime, timedelta, timezone
import json
import os
from pathlib import Path
import sqlite3
import tempfile

from database.facebook_aggregates import TABLE, clean_summary, connect

def build_export(db, now=None):
    now = now or datetime.now(timezone.utc)
    conn, tables = connect(db, "ro")
    rows = []
    try:
        if TABLE in tables:
            rows = conn.execute(
                "SELECT generated_at, aggregate_json FROM facebook_collection_snapshots "
                "ORDER BY generated_at DESC, workflow_run_id DESC LIMIT 1000"
            ).fetchall()
    finally:
        conn.close()
    daily = {}
    latest = None
    cutoff = now.date() - timedelta(days=29)
    for stamp, raw in rows:
        sample = clean_summary(json.loads(raw))
        if sample["generated_at"] != stamp:
            raise ValueError("Snapshot date mismatch")
        t = datetime.fromisoformat(stamp)
        if t > now:
            raise ValueError("Future snapshot")
        if latest is None:
            latest = sample
        day = t.date()
        if day >= cutoff and day.isoformat() not in daily:
            daily[day.isoformat()] = sample
    return {
        "schema_version": 1, "platform": "facebook",
        "aggregation_scope": "bounded_sample", "representative_sample": False,
        "history_method": "latest_successful_sample_per_utc_day",
        "history_window_days": 30,
        "status": "OK" if latest is not None else "NO_DATA",
        "latest": latest,
        "daily_history": [{"day": day, "rows_received": v["rows_received"],
                           "usable_text_rows": v["usable_text_rows"],
                           "migration_keyword_matches": v["migration_keyword_matches"],
                           "classification_method": v["classification_method"]}
                          for day, v in sorted(daily.items())],
    }

def write_export(doc, output):
    output = Path(output)
    fd, filename = tempfile.mkstemp(prefix=".facebook-export-", dir=output.parent)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(doc, f, ensure_ascii=False, indent=2, allow_nan=False)
            f.write("\n")
        os.replace(filename, output)
    finally:
        if os.path.exists(filename):
            os.unlink(filename)

def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--db", default="database/migration_osint_monitor.db")
    p.add_argument("--output", default="facebook-aggregate.json")
    args = p.parse_args()
    try:
        doc = build_export(args.db)
        # A missing snapshot after a prior publish could indicate a cache miss.
        # Retain a previous nonempty report instead of replacing it with NO_DATA.
        output = Path(args.output)
        if doc["status"] == "NO_DATA" and output.exists():
            old = json.loads(output.read_text(encoding="utf-8"))
            if old.get("status") == "OK":
                raise ValueError("Previously published samples not found")
        write_export(doc, output)
        print("FACEBOOK DASHBOARD EXPORT OK:", doc["status"],
              "history days:", len(doc["daily_history"]))
        return 0
    except (OSError, sqlite3.Error, ValueError, TypeError, KeyError):
        print("FACEBOOK DASHBOARD EXPORT FAILED; previous report retained")
        return 1

if __name__ == "__main__":
    raise SystemExit(main())

