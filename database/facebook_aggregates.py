"""Aggregate-only Facebook storage in the existing monitor SQLite database.

The monitor's primary workflow is the sole writer. Never insert synthetic
individual posts into posts, collected_posts or event tables.
"""
from __future__ import annotations

import argparse
from datetime import datetime, timezone
import json
from pathlib import Path
import re
import sqlite3

TABLE = "facebook_collection_snapshots"
REQUIRED_TABLES = {"posts", "collected_posts", "monitor_runs"}
LANGS = ("en", "ru", "ar", "fr", "es", "other", "unknown")
TOPICS = ("policy_legal", "humanitarian", "public_discourse", "border_security")
COUNTS = ("rows_received", "duplicate_rows", "invalid_rows", "older_than_7_days",
          "empty_text_rows", "unrelated_rows", "migration_keyword_matches", "usable_text_rows")
METHODS = {"2.2": "multilingual_keyword_screen_v1", "2.3": "shared_migration_lexicon_v2"}

class SnapshotError(ValueError):
    pass

def count(value, maximum=15):
    if type(value) is not int or not 0 <= value <= maximum:
        raise SnapshotError("Invalid aggregate counter")
    return value

def clean_summary(report):
    if not isinstance(report, dict):
        raise SnapshotError("Invalid report")
    version = report.get("collector_version")
    if (report.get("schema_version") != 1 or not isinstance(version,str) or version not in METHODS
        or report.get("platform") != "facebook" or report.get("mode") != "collect"
        or report.get("status") not in ("OK", "EMPTY")
        or report.get("aggregation_scope") != "bounded_sample"
        or report.get("representative_sample") is not False
        or report.get("sample_window_days") != 7
        or report.get("classification_method") != METHODS[version]):
        raise SnapshotError("Incompatible Facebook aggregate report")
    try:
        stamp = datetime.fromisoformat(report["generated_at"].replace("Z", "+00:00"))
        if stamp.tzinfo is None:
            raise ValueError()
        stamp = stamp.astimezone(timezone.utc)
    except (ValueError, TypeError, KeyError, AttributeError, OverflowError):
        raise SnapshotError("Invalid generation time") from None
    groups = count(report.get("approved_groups"), 3)
    per_group = count(report.get("posts_per_group_requested"), 10)
    if not 1 <= groups <= 3 or per_group != (10 if groups == 1 else 5):
        raise SnapshotError("Invalid collection limit")
    numbers = {k: count(report.get(k)) for k in COUNTS}
    n = numbers["rows_received"]
    relevant = numbers["migration_keyword_matches"]
    usable = numbers["usable_text_rows"]
    if n > groups * per_group or (report["status"] == "EMPTY") != (n == 0):
        raise SnapshotError("Collection status or limit mismatch")
    if (sum(numbers[k] for k in COUNTS[1:-1]) != n
        or usable != numbers["unrelated_rows"] + relevant):
        raise SnapshotError("Counter totals do not reconcile")
    def breakdown(key, names):
        raw = report.get(key)
        if not isinstance(raw, dict) or set(raw) != set(names):
            raise SnapshotError("Invalid aggregate breakdown")
        return {k: count(raw[k], relevant) for k in names}
    langs = breakdown("language_estimates", LANGS)
    topics = breakdown("keyword_topic_hits", TOPICS)
    if sum(langs.values()) != relevant:
        raise SnapshotError("Language totals do not reconcile")
    # Explicit allowlist; never persist unknown keys, even in nested objects.
    return {"schema_version": 1, "collector_version": version, "platform": "facebook",
            "mode": "collect", "status": report["status"], "generated_at": stamp.isoformat(),
            "aggregation_scope": "bounded_sample", "representative_sample": False,
            "sample_window_days": 7, "approved_groups": groups,
            "posts_per_group_requested": per_group, **numbers,
            "language_estimates": langs, "keyword_topic_hits": topics,
            "classification_method": METHODS[version]}

def check_run_id(run_id):
    if not isinstance(run_id, str) or not re.fullmatch(r"[0-9]{1,30}", run_id):
        raise SnapshotError("Invalid workflow run ID")
    return run_id

def connect(path, mode):
    db = Path(path).resolve()
    if not db.is_file():
        raise SnapshotError("Existing monitor database not found")
    conn = sqlite3.connect(db.as_uri() + "?mode=" + mode, uri=True, timeout=15)
    try:
        tables = {r[0] for r in conn.execute(
            "SELECT name FROM sqlite_master WHERE type='table'")}
        if not REQUIRED_TABLES <= tables:
            raise SnapshotError("Not the expected monitor database")
        return conn, tables
    except Exception:
        conn.close()
        raise

def preflight(path, run_id):
    run_id = check_run_id(run_id)
    conn, tables = connect(path, "ro")
    try:
        if TABLE in tables and conn.execute(
            "SELECT 1 FROM facebook_collection_snapshots WHERE workflow_run_id=?", (run_id,)
        ).fetchone():
            raise SnapshotError("This workflow run has already stored a snapshot; do not recollect")
    finally:
        conn.close()

def save_snapshot(path, run_id, report):
    run_id = check_run_id(run_id)
    safe = clean_summary(report)
    encoded = json.dumps(safe, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    conn, _ = connect(path, "rw")
    try:
        with conn:
            conn.execute("BEGIN IMMEDIATE")
            conn.execute("""CREATE TABLE IF NOT EXISTS facebook_collection_snapshots (
                workflow_run_id TEXT PRIMARY KEY NOT NULL,
                generated_at TEXT NOT NULL,
                status TEXT NOT NULL,
                rows_received INTEGER NOT NULL,
                migration_keyword_matches INTEGER NOT NULL,
                aggregate_json TEXT NOT NULL
            )""")
            prev = conn.execute(
                "SELECT aggregate_json FROM facebook_collection_snapshots WHERE workflow_run_id=?",
                (run_id,)).fetchone()
            if prev:
                if prev[0] != encoded:
                    raise SnapshotError("A different snapshot already exists for this workflow run")
                return "ALREADY_SAVED"
            conn.execute("""INSERT INTO facebook_collection_snapshots
                (workflow_run_id, generated_at, status, rows_received,
                 migration_keyword_matches, aggregate_json) VALUES (?, ?, ?, ?, ?, ?)""",
                (run_id, safe["generated_at"], safe["status"], safe["rows_received"],
                 safe["migration_keyword_matches"], encoded))
        return "SAVED"
    finally:
        conn.close()

def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--db", default="database/migration_osint_monitor.db")
    p.add_argument("--run-id", required=True)
    opt = p.add_mutually_exclusive_group(required=True)
    opt.add_argument("--check", action="store_true")
    opt.add_argument("--summary", type=Path)
    args = p.parse_args()
    try:
        if args.check:
            preflight(args.db, args.run_id)
            print("FACEBOOK DATABASE PREFLIGHT OK")
        else:
            if args.summary.stat().st_size > 65536:
                raise SnapshotError("Aggregate report too large")
            data = json.loads(args.summary.read_text(encoding="utf-8"))
            print("FACEBOOK AGGREGATE " + save_snapshot(args.db, args.run_id, data))
        return 0
    except (SnapshotError, sqlite3.Error, OSError, ValueError):
        # Exception details may include untrusted payload values.
        print("FACEBOOK DATABASE CHECK OR WRITE FAILED; inspect configuration privately")
        return 1

if __name__ == "__main__":
    raise SystemExit(main())


