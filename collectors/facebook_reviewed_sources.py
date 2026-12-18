"""Reviewed public issue-discussion sources for the existing aggregate collector.

Review candidates outside the public repository. This module accepts only
an explicitly reviewed public source registry; never automatically enables
search results, individual profiles or private communities.
"""
from __future__ import annotations

import argparse
from datetime import date, datetime, timezone
import json
import os
from pathlib import Path
import sys

from collectors.facebook_collector import CollectorError, group_url, main as collector_main

ROOT = Path(__file__).resolve().parents[1]
DEFAULT = ROOT / "config/facebook_reviewed_sources.json"
TYPES = {"public_institution", "news_media", "public_policy_organization", "public_policy_discussion"}
SOURCE_KEYS = {"url", "source_type", "public_access", "approved", "reviewed_on"}

def load_registry(path=DEFAULT, today=None):
    today = today or datetime.now(timezone.utc).date()
    if Path(path).stat().st_size > 64 * 1024:
        raise CollectorError("Reviewed source registry too large")
    doc = json.loads(Path(path).read_text(encoding="utf-8"))
    if not isinstance(doc, dict) or set(doc) != {"schema_version", "sources"} or type(doc["schema_version"]) is not int or doc["schema_version"] != 1:
        raise CollectorError("Invalid reviewed source registry schema")
    records = doc["sources"]
    if not isinstance(records, list) or len(records) > 100:
        raise CollectorError("Invalid reviewed source registry size")
    urls = []
    for row in records:
        if not isinstance(row, dict) or set(row) != SOURCE_KEYS:
            raise CollectorError("Invalid reviewed source record")
        if (row["approved"] is not True or not isinstance(row["source_type"], str)
            or row["source_type"] not in TYPES):
            raise CollectorError("Registry may contain only reviewed public issue sources")
        if not (row["public_access"] == "verified_public" or
                (row["source_type"] == "public_policy_discussion" and
                 row["public_access"] == "public_in_export")):
            raise CollectorError("Missing or unsupported public access evidence")
        reviewed = date.fromisoformat(row["reviewed_on"])
        if reviewed > today or (today-reviewed).days > 90:
            raise CollectorError("Source review expired or invalid")
        url = group_url(row["url"])
        if url in urls:
            raise CollectorError("Duplicate reviewed source")
        urls.append(url)
    return sorted(urls)

def sample_slot(now=None):
    """UTC half-day slot; the scheduled 06:00 and 18:00 runs differ."""
    now = now or datetime.now(timezone.utc)
    if now.tzinfo is None:
        raise ValueError("Timezone-aware datetime required")
    return "morning" if now.astimezone(timezone.utc).hour < 12 else "evening"

def choose_sources(urls, today=None, slot=None):
    """Rotate reviewed public sources; disjoint half-day batches if possible.

    With four sources, use two per slot. With more than six, take a rolling
    six-source daily window and split into two batches of at most three.
    A single available source cannot be split; use it in either slot.
    """
    now = datetime.now(timezone.utc)
    today = today or now.date()
    slot = slot or sample_slot(now)
    if slot not in ("morning", "evening"):
        raise ValueError("Invalid sample slot")
    urls = sorted(set(urls))
    n = len(urls)
    if n <= 1:
        return urls
    width = min(n, 6)
    start = (today.toordinal() * (6 if n > 6 else 1)) % n
    window = [urls[(start+i) % n] for i in range(width)]
    split = (width+1)//2
    return window[:split] if slot == "morning" else window[split:]

def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--registry", type=Path, default=DEFAULT)
    p.add_argument("--validate", action="store_true", help="Offline check (empty registry allowed)")
    p.add_argument("--output", type=Path)
    p.add_argument("--slot", choices=("auto", "morning", "evening"), default="auto", help="UTC half-day selection; auto uses run time")
    args = p.parse_args(argv)
    try:
        now = datetime.now(timezone.utc)
        urls = load_registry(args.registry, today=now.date())
        slot = sample_slot(now) if args.slot == "auto" else args.slot
        chosen = choose_sources(urls, today=now.date(), slot=slot)
        print(f"Facebook sample slot (UTC): {slot}")
        print(f"Reviewed public issue sources: {len(urls)}")
        print(f"Selected sources: {len(chosen)}")
        if args.validate:
            return 0
        if not args.output:
            raise CollectorError("Output path required")
        if not chosen:
            print("NO_APPROVED_SOURCES — no Apify run started")
            return 2
        # The existing collector already enforces limits, minimizes results,
        # and produces the aggregate schema accepted by the SQLite importer.
        # The environment is restored afterwards, and no URLs are printed.
        keys = ("FACEBOOK_PUBLIC_GROUP_URLS", "FACEBOOK_TEST_GROUP_URL")
        prior = {k: os.environ.get(k) for k in keys}
        try:
            os.environ["FACEBOOK_PUBLIC_GROUP_URLS"] = json.dumps(chosen)
            os.environ.pop("FACEBOOK_TEST_GROUP_URL", None)
            return collector_main(["--mode", "collect", "--output", str(args.output)])
        finally:
            for k, v in prior.items():
                if v is None:
                    os.environ.pop(k, None)
                else:
                    os.environ[k] = v
    except (OSError, ValueError, TypeError, CollectorError):
        print("Reviewed Facebook source configuration invalid; no collection started", file=sys.stderr)
        return 1

if __name__ == "__main__":
    raise SystemExit(main())

