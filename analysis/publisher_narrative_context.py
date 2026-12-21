"""Cross-platform thematic timing for authorized public publisher material only.

No scraper or group/user/account linkage, no authors, URLs, text, embeddings or
per-record outputs. A platform-day topic is reportable only with >=5 texts.
Earliest reportable day is not an origin, adoption or causal inference.
"""
from __future__ import annotations

import argparse
from collections import Counter
from datetime import datetime, timedelta, timezone
import json
import os
from pathlib import Path
import sys
import unicodedata

from analysis.publisher_semantics import (
    MODEL, REVISION, THEMES, LABELS, MIN_SCORE, MIN_MARGIN, lexical,
    clean_text, semantic_labels, InputError,
)

PLATFORMS = ("facebook", "x", "reddit", "mastodon", "telegram")
KINDS = ("public_editorial_publisher", "public_institutional_publisher")
MIN_CELL = 5
MAX_RECORDS = 100
MAX_BYTES = 48_000
WINDOW_DAYS = 30
REPORT_THEMES = ("policy_legal", "humanitarian_services", "public_discourse")
FIELDS = {"platform", "source_class", "published_at", "text"}


def parse_date(value):
    if not isinstance(value, str) or len(value) > 40:
        raise InputError("Invalid date")
    dt = datetime.fromisoformat(value.replace("Z", "+00:00"))
    if dt.tzinfo is None:
        raise InputError("Timezone required")
    return dt.astimezone(timezone.utc)


def load_batch(raw, now):
    if len(raw.encode("utf-8")) > MAX_BYTES:
        raise InputError("Batch too large")
    obj = json.loads(raw)
    if not isinstance(obj, dict) or set(obj) != {"authorized", "scope", "records"}:
        raise InputError("Invalid batch")
    if obj["authorized"] is not True or obj["scope"] != "public_publisher_original_publications":
        raise InputError("Only authorized original publisher publications")
    rows = obj["records"]
    if not isinstance(rows, list) or not 1 <= len(rows) <= MAX_RECORDS:
        raise InputError("Invalid batch size")
    start = now.date() - timedelta(days=WINDOW_DAYS-1)
    unique = {}
    for row in rows:
        if not isinstance(row, dict) or set(row) != FIELDS:
            raise InputError("Unexpected record fields")
        platform, kind = row["platform"], row["source_class"]
        if platform not in PLATFORMS or kind not in KINDS:
            raise InputError("Invalid platform or publisher source class")
        stamp = parse_date(row["published_at"])
        if stamp > now or stamp.date() < start:
            raise InputError("Outside publication window")
        value = row["text"]
        if not isinstance(value, str) or not 30 <= len(value) <= 2500:
            raise InputError("Invalid text")
        text = clean_text(value)
        if len(text) < 30:
            continue
        # Exact within-platform duplicates in the entire window counted once.
        # No cross-platform linking or persistent fingerprint.
        key = (platform, unicodedata.normalize("NFKC", text).casefold())
        day = stamp.date().isoformat()
        old = unique.get(key)
        if old is None or day < old[1]:
            unique[key] = (platform, day, text)
    return list(unique.values())


def base_context(path):
    """Existing dashboard aggregate, only non-operational broad topic counts.
    Never combine its sample timestamps with actual publication timestamps.
    """
    if not path.is_file():
        return None
    d = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(d, dict) or d.get("schema_version") != 1 or d.get("status") != "OK" or d.get("method") != "related_theme_context_v1" or d.get("narrative_identity_matched") is not False:
        return None
    fb_base = d.get("facebook_usable")
    other = d.get("other_platform_cell_posts")
    def count(n):
        return type(n) is int and n >= 0
    if not count(fb_base) or not isinstance(other,dict) or not all(count(other.get(p)) for p in PLATFORMS[1:]):
        return None
    bases = {"facebook": fb_base, **{p:other[p] for p in PLATFORMS[1:]}}
    themes = {}
    for item in d.get("themes", []):
        if not isinstance(item,dict) or item.get("theme") not in ("policy_legal","humanitarian"):
            continue
        fb = item.get("facebook_hits")
        values = item.get("other_platform_topic_posts")
        if not count(fb) or not isinstance(values,dict) or not all(count(values.get(p)) for p in PLATFORMS[1:]):
            return None
        cells = {"facebook":fb, **{p:values[p] for p in PLATFORMS[1:]}}
        if any(cells[p] > bases[p] for p in PLATFORMS):
            return None
        themes[item["theme"]] = cells
    if set(themes) != {"policy_legal","humanitarian"}:
        return None
    try:
        # Metadata only; keep UTC dates, not individual post times.
        dates = [datetime.strptime(d[k],"%Y-%m-%d").date().isoformat() for k in ("window_start_utc_day","window_end_utc_day")]
    except (ValueError,TypeError,KeyError):
        return None
    return {"window_utc_days": dates, "denominators": bases, "themes": themes,
            "comparable_publication_times": False, "representative": False}


def aggregate(rows, context, now, classifier=semantic_labels):
    report = {
        "schema_version": 1, "method": "publisher_public_policy_context_v1",
        "model": MODEL, "revision": REVISION, "generated_at": now.isoformat(),
        "scope": "authorized_public_publisher_publications_only",
        "publication_granularity": "UTC_day", "minimum_cell_texts": MIN_CELL,
        "representative": False, "narrative_identity_matched": False,
        "causal_transfer_inferred": False, "window_days": WINDOW_DAYS,
        "existing_context": context,
        "thresholds": {"min_cosine":MIN_SCORE,"min_margin":MIN_MARGIN,"calibrated":False},
    }
    if rows is None:
        return {**report,"status":"NO_PUBLISHER_BATCH","publisher":None}
    totals = Counter(p for p,day,text in rows)
    # Platform totals below floor are not exported at all.
    coverage = {p:totals[p] if totals[p] >= MIN_CELL else None for p in PLATFORMS}
    if not any(n is not None for n in coverage.values()):
        return {**report,"status":"SMALL_SAMPLE","publisher":{"platform_texts":coverage,"themes":[]}}
    texts = [text for _,_,text in rows]
    labels = list(classifier(texts))
    if len(labels) != len(rows) or any(t not in LABELS for t in labels):
        raise InputError("Invalid model labels")
    semantic, words = Counter(), Counter()
    for (platform,day,text), label in zip(rows, labels):
        semantic[(platform,day,label)] += 1
        words[(platform,day,lexical(text))] += 1
    themes = []
    for theme in REPORT_THEMES:
        cells = []
        first = {}
        for (platform,day,topic), n in sorted(semantic.items(), key=lambda x:(x[0][1],x[0][0],x[0][2])):
            if topic != theme or n < MIN_CELL:
                continue
            lexical_n = words[(platform,day,theme)]
            cells.append({"platform":platform,"day":day,"semantic":n,
                          "lexical":lexical_n if lexical_n >= MIN_CELL else None})
            first.setdefault(platform, day)
        earliest = min(first.values()) if first else None
        offsets = [
            {"platform":p,"first_reportable_utc_day":first[p],
             "day_offset":(datetime.fromisoformat(first[p])-datetime.fromisoformat(earliest)).days}
            for p in PLATFORMS if p in first
        ]
        themes.append({"theme":theme,"cells":cells,"first_reportable_days":offsets,
                       "platforms_with_reportable_cells":len(first)})
    return {**report,"status":"OK","publisher":{"platform_texts":coverage,"themes":themes}}


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--mode",choices=("context_only","publisher_compare"),required=True)
    parser.add_argument("--output",type=Path,required=True)
    parser.add_argument("--existing-context",type=Path,default=Path("facebook-topic-context.json"))
    args=parser.parse_args()
    now=datetime.now(timezone.utc)
    try:
        context=base_context(args.existing_context)
        rows=None if args.mode=="context_only" else load_batch(os.environ.get("PUBLIC_PUBLISHER_TOPIC_BATCH",""),now)
        report=aggregate(rows,context,now)
        args.output.write_text(json.dumps(report,indent=2,ensure_ascii=False)+"\n",encoding="utf-8")
        print(json.dumps(report,indent=2,ensure_ascii=False))
    except Exception as exc:
        # No serialized inputs, URLs, post text or tracebacks.
        print("Publisher context failed: "+type(exc).__name__,file=sys.stderr)
        return 1
    return 0


if __name__=="__main__":
    sys.exit(main())
