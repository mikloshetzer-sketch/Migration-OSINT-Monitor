"""Read-only adapter for explicitly reviewed public-policy publisher publications.

Does not discover accounts or query the unreviewed corpus. Only explicitly
approved editorial/institutional original publications may be loaded.
No text, identifiers, fingerprints, or row-level results are exported.
"""
from __future__ import annotations

import argparse
from collections import Counter
from contextlib import closing
from datetime import datetime, timedelta, timezone
import hashlib
import json
import os
from pathlib import Path
import re
import sqlite3

PLATFORMS = ("x", "reddit", "mastodon", "telegram", "facebook")
KINDS = ("public_editorial_publisher", "public_institutional_publisher")
LIMIT = 100
MIN_CELL = 5
MAX_BYTES = 48_000
WINDOW = 30
REQUIRED = {"source", "source_post_id", "text", "published_at", "is_noise", "is_operational"}
SCOPE = "reviewed_public_publisher_policy_publications"
FIELDS = {"platform", "source_post_id", "source_class", "content_sha256"}

class AdapterError(ValueError):
    pass

def parse_manifest(raw: str):
    if not raw:
        return None
    if len(raw.encode("utf-8")) > MAX_BYTES:
        raise AdapterError("manifest_size")
    try:
        obj = json.loads(raw)
    except ValueError:
        raise AdapterError("manifest_json") from None
    if not isinstance(obj, dict) or set(obj) != {"authorized", "scope", "records"} or obj["authorized"] is not True or obj["scope"] != SCOPE:
        raise AdapterError("manifest_scope")
    rows = obj["records"]
    if not isinstance(rows, list) or not 1 <= len(rows) <= LIMIT:
        raise AdapterError("manifest_count")
    seen = set()
    for r in rows:
        if not isinstance(r, dict) or set(r) != FIELDS:
            raise AdapterError("manifest_fields")
        if r["platform"] not in PLATFORMS or r["source_class"] not in KINDS:
            raise AdapterError("manifest_class")
        post_id, fingerprint = r["source_post_id"], r["content_sha256"]
        if not isinstance(post_id, str) or not 1 <= len(post_id) <= 255 or any(ord(c) < 32 for c in post_id):
            raise AdapterError("manifest_id")
        if not isinstance(fingerprint, str) or re.fullmatch(r"[a-f0-9]{64}", fingerprint) is None:
            raise AdapterError("manifest_hash")
        key = (r["platform"], post_id)
        if key in seen:
            raise AdapterError("manifest_duplicate")
        seen.add(key)
    return rows

def utc_time(value):
    if not isinstance(value, str) or len(value) > 40:
        return None
    try:
        dt = datetime.fromisoformat(value.replace("Z", "+00:00"))
        # Monitor uses naive UTC SQLite timestamps.
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return dt.astimezone(timezone.utc)
    except ValueError:
        return None

def eligible_batch(db_path: Path, manifest, now: datetime):
    """Return a transient batch in the existing publisher comparison schema.
    Caller must not serialize or publish it. Absent review: do not read any texts.
    """
    if not db_path.is_file():
        raise AdapterError("database_missing")
    with closing(sqlite3.connect(db_path.resolve().as_uri() + "?mode=ro", uri=True)) as db:
        db.execute("PRAGMA query_only=ON")
        columns = {r[1] for r in db.execute("PRAGMA table_info(collected_posts)")}
        if not REQUIRED.issubset(columns):
            raise AdapterError("database_schema")
        if manifest is None:
            return None, Counter()
        out, reasons = [], Counter()
        start = now.date() - timedelta(days=WINDOW-1)
        for ref in manifest:
            # Only exact IDs independently reviewed as original public publisher
            # content. Do not select author, location, URLs, or other fields.
            rows = db.execute(
                """SELECT text,published_at,is_noise,is_operational
                   FROM collected_posts
                   WHERE source IN (?,?) AND source_post_id=? LIMIT 2""",
                (ref["platform"].upper(), ref["platform"], ref["source_post_id"]),
            ).fetchall()
            if len(rows) != 1:
                reasons["missing_or_ambiguous"] += 1
                continue
            text, stamp, noise, operational = rows[0]
            if noise != 0 or operational != 0:
                reasons["excluded"] += 1
                continue
            if not isinstance(text, str) or not 30 <= len(text) <= 2500:
                reasons["invalid_content"] += 1
                continue
            if hashlib.sha256(text.encode("utf-8")).hexdigest() != ref["content_sha256"]:
                reasons["review_changed"] += 1
                continue
            dt = utc_time(stamp)
            if dt is None or dt > now or dt.date() < start:
                reasons["outside_window"] += 1
                continue
            out.append({"platform":ref["platform"],"source_class":ref["source_class"],
                        "published_at":dt.isoformat(),"text":text})
        batch = {"authorized":True,"scope":"public_publisher_original_publications","records":out}
        if len(json.dumps(batch,ensure_ascii=False).encode("utf-8")) > MAX_BYTES:
            raise AdapterError("batch_size")
        return batch, reasons

def audit(db_path, raw, now):
    manifest = parse_manifest(raw)
    batch, reasons = eligible_batch(db_path, manifest, now)
    counts = Counter(x["platform"] for x in batch["records"]) if batch else Counter()
    # Do not expose row-level values or small platform/reason cells.
    hide = lambda n: n if n >= MIN_CELL else None
    status = "NO_REVIEW_MANIFEST" if manifest is None else (
        "READY_FOR_AGGREGATE" if any(n >= MIN_CELL for n in counts.values()) else "INSUFFICIENT_REVIEWED_SAMPLE")
    return {"schema_version":1,"method":"reviewed_publisher_db_adapter_v1",
            "generated_at":now.isoformat(),"status":status,"db_schema_ok":True,
            "minimum_cell":MIN_CELL,"window_utc_days":WINDOW,
            "reviewed_records":hide(len(manifest or [])),
            "eligible_records":hide(sum(counts.values())),
            "eligible_by_platform":{p:hide(counts[p]) for p in PLATFORMS},
            "exclusion_counts":{k:hide(reasons[k]) for k in ("missing_or_ambiguous","excluded","invalid_content","review_changed","outside_window")},
            "source_db_modified":False,"content_exported":False,"credentials_exported":False,
            "narrative_assignments_modified":False,"verified_reshares":None}

def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--db", type=Path, default=Path("database/migration_osint_monitor.db"))
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    try:
        result = audit(args.db, os.environ.get("PUBLIC_PUBLISHER_DB_REVIEW",""),datetime.now(timezone.utc))
        args.output.write_text(json.dumps(result,indent=2,ensure_ascii=False)+"\n",encoding="utf-8")
        print(json.dumps(result,indent=2,ensure_ascii=False))
    except Exception as exc:
        # Never print arbitrary exception messages containing user data.
        print("Publisher database adapter failed: "+type(exc).__name__)
        return 1
    return 0

if __name__ == "__main__":
    raise SystemExit(main())
