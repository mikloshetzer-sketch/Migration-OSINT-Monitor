"""Coarse aggregate theme context, never a post/author or narrative identity join."""
from __future__ import annotations
import argparse
from datetime import date, datetime, timedelta, timezone
import json
from pathlib import Path
from dashboard.export_facebook_aggregates import write_export
from database.facebook_aggregates import clean_summary

# Related categories, not equivalent classifiers. No mapping for public_discourse.
THEMES = {"policy_legal": "migration_policy", "humanitarian": "humanitarian_situation",
          "border_security": "border_security"}
PLATFORMS = ("x", "reddit", "mastodon", "telegram")

def timestamp(value):
    dt = datetime.fromisoformat(value.replace("Z", "+00:00"))
    if dt.tzinfo is None:
        raise ValueError("Missing timezone")
    return dt.astimezone(timezone.utc)

def build_context(facebook, regional, narratives):
    if facebook.get("platform") != "facebook" or facebook.get("schema_version") != 1:
        raise ValueError("Unknown Facebook export")
    if facebook.get("status") == "NO_DATA" and facebook.get("latest") is None:
        return {"schema_version": 1, "status": "NO_DATA"}
    if facebook.get("status") != "OK":
        raise ValueError("Invalid Facebook state")
    fb = clean_summary(facebook["latest"])
    stamp = timestamp(fb["generated_at"])
    lo = (stamp - timedelta(days=7)).date()
    hi = stamp.date()
    reg_stamp = timestamp(regional["generated_at"])
    nar_stamp = timestamp(narratives["generated_at"])
    cells = regional["filter_cells"]
    timelines = narratives["timelines"]
    if not isinstance(cells, list) or not isinstance(timelines, list):
        raise ValueError("Invalid thematic inputs")
    dates = set()
    counts = {p: {k: 0 for k in THEMES} for p in PLATFORMS}
    totals = dict.fromkeys(PLATFORMS, 0)
    for cell in cells:
        day = date.fromisoformat(cell["date"])
        if not lo <= day <= hi:
            continue
        p = cell["platform"]
        if p not in PLATFORMS:
            continue
        count = cell["count"]
        if type(count) is not int or count < 0 or not isinstance(cell["topics"], list):
            raise ValueError("Invalid regional aggregate cell")
        dates.add(day.isoformat())
        totals[p] += count
        labels = set(cell["topics"])
        for fb_key, other_key in THEMES.items():
            if other_key in labels:
                counts[p][fb_key] += count
    clusters = dict.fromkeys(THEMES, 0)
    for row in timelines:
        daily = row["daily_posts"]
        if not isinstance(daily, dict):
            raise ValueError("Invalid daily narrative aggregates")
        if not any(lo <= date.fromisoformat(d) <= hi and type(n) is int and n > 0
                   for d, n in daily.items()):
            continue
        label = row["label"]["topic"]
        for fb_key, other_key in THEMES.items():
            if label == other_key:
                clusters[fb_key] += 1
    omitted = regional.get("filter_cells_omitted_posts")
    if type(omitted) is not int or omitted < 0:
        omitted = None
    return {"schema_version": 1, "status": "OK",
        "method": "related_theme_context_v1", "facebook_sample_at": stamp.isoformat(),
        "regional_generated_at": reg_stamp.isoformat(), "narrative_generated_at": nar_stamp.isoformat(),
        "window_start_utc_day": lo.isoformat(), "window_end_utc_day": hi.isoformat(),
        "regional_days_with_cells": sorted(dates), "regional_export_omitted_cells_posts": omitted,
        "facebook_classification_method": fb["classification_method"],
        "facebook_usable": fb["usable_text_rows"], "facebook_migration_matches": fb["migration_keyword_matches"],
        "other_platform_cell_posts": totals,
        "themes": [{"theme": k, "regional_topic": v,
                    "facebook_hits": fb["keyword_topic_hits"][k],
                    "other_platform_topic_posts": {p: counts[p][k] for p in PLATFORMS},
                    "existing_narrative_clusters": clusters[k]}
                   for k,v in THEMES.items()],
        "unmapped_public_discourse_hits": fb["keyword_topic_hits"]["public_discourse"],
        "representative_sample": False, "narrative_identity_matched": False,
        "publication_order_inferred": False}

def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--facebook", default="facebook-aggregate.json")
    parser.add_argument("--regional", default="regional-intelligence.json")
    parser.add_argument("--narratives", default="narrative-timelines.json")
    parser.add_argument("--output", default="facebook-topic-context.json")
    args = parser.parse_args()
    try:
        docs = [json.loads(Path(p).read_text(encoding="utf-8")) for p in (args.facebook,args.regional,args.narratives)]
        out = build_context(*docs)
        write_export(out,args.output)
        print("FACEBOOK TOPIC CONTEXT EXPORT:",out["status"])
        return 0
    except (OSError,ValueError,TypeError,KeyError,AttributeError):
        print("FACEBOOK TOPIC CONTEXT FAILED; previous published version retained")
        return 1
if __name__=="__main__":
    raise SystemExit(main())

