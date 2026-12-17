"""Offline inspection of Apify group discovery exports. No API calls."""
from __future__ import annotations

import argparse
import collections
import json
import re
import sys
import unicodedata
from pathlib import Path
from urllib.parse import urlsplit

ROOT = Path(__file__).resolve().parents[1]
KEYWORDS = ROOT / "config/facebook_keywords.json"
ID_PATTERN = re.compile(r"[A-Za-z0-9._-]{1,150}\Z")
HOSTS = {"facebook.com", "www.facebook.com", "m.facebook.com"}
# Broad public-discourse vocabulary; not a classifier of private people.
TOPIC_TERMS = {
    "ar": ["هجر", "لجوء", "لاجئ", "مهاجر", "الهجره"],
    "en": ["immigration", "migration", "migrant", "refugee", "asylum"],
    "ru": ["миграц", "мигрант", "бежен", "убежищ", "эмигрант"],
    "fr": ["migration", "migrant", "réfugi", "asile", "immigration"],
    "es": ["migración", "migracion", "migrante", "refugi", "asilo"],
}
NOISE_TERMS = ["ornitho", "birding", "lepidoptera", "papillon", "genealogy",
               "genealogia", "genealogía", "rautatie", "poker", "butterfly",
               "bird migration", "animal migration", "pony", "jet skis"]

def norm(value):
    return unicodedata.normalize("NFKC", str(value or "")).casefold()

def group_identity(row):
    """Validate the group-only URL, reject mismatched IDs and canonicalize."""
    try:
        p = urlsplit(str(row.get("groupUrl") or ""))
        if p.scheme != "https" or p.hostname not in HOSTS or p.username or p.password or p.port:
            return None
        parts = p.path.strip("/").split("/")
        if len(parts) != 2 or parts[0] != "groups" or not ID_PATTERN.fullmatch(parts[1]):
            return None
        slug = parts[1].casefold()
        raw_id = str(row.get("groupId") or "").casefold()
        if raw_id and raw_id != slug:
            # Do not silently join identities based on unverified data.
            return None
        return slug, f"https://www.facebook.com/groups/{slug}/"
    except (ValueError, TypeError):
        return None

def query_language(query, keywords):
    query = norm(query)
    for lang, words in keywords.items():
        if query in {norm(w) for w in words}:
            return lang
    if re.search(r"[\u0600-\u06ff]", query):
        return "ar"
    if re.search(r"[\u0400-\u04ff]", query):
        return "ru"
    return "unknown"

def assess(row):
    name = norm(row.get("groupName"))
    snippet = norm(row.get("descriptionSnippet") or row.get("sourceSnippet"))
    visibility = norm(row.get("privacyLabel") or row.get("privacyDescription") or row.get("visibility"))
    if ("private" in visibility or "only members can see" in snippet or
            "only members can see" in visibility):
        return "excluded_access"
    if name in {"", "facebook"} or "when this happens, it's usually because" in snippet:
        return "unavailable_or_unknown"
    if any(w in name for w in NOISE_TERMS):
        return "likely_irrelevant"
    matched_title = any(w in name for terms in TOPIC_TERMS.values() for w in terms)
    matched_snippet = any(w in snippet for terms in TOPIC_TERMS.values() for w in terms)
    if matched_title:
        return "review_title_match"
    if matched_snippet:
        return "review_snippet_match"
    return "unclassified"

def build_registry(datasets, keywords):
    registry = {}
    counts = collections.Counter()
    query_counts = collections.Counter()
    for rows in datasets:
        if not isinstance(rows, list):
            raise ValueError("Expected top-level JSON array from group search export")
        for row in rows:
            counts["input_records"] += 1
            if not isinstance(row, dict):
                counts["invalid_records"] += 1
                continue
            identity = group_identity(row)
            if identity is None:
                counts["invalid_records"] += 1
                continue
            group_id, url = identity
            lang = query_language(row.get("query"), keywords)
            query_counts[lang] += 1
            status = assess(row)
            if group_id in registry:
                counts["duplicate_records"] += 1
                previous = registry[group_id]
                previous["query_languages"] = sorted(set(previous["query_languages"]) | {lang})
                # Never upgrade conflicting access indications.
                if status == "excluded_access":
                    previous["review_status"] = status
                continue
            registry[group_id] = {
                "group_id": group_id,
                "group_url": url,
                "group_name": str(row.get("groupName") or "")[:300],
                "review_status": status,
                "query_languages": [lang],
                "public_access": "unverified",
                "enabled": False
            }
    ordered = sorted(registry.values(), key=lambda r: r["group_id"])
    summary = {
        "schema_version": 1,
        "input_records": counts["input_records"],
        "invalid_records": counts["invalid_records"],
        "duplicate_records": counts["duplicate_records"],
        "unique_groups": len(ordered),
        "review_status_counts": dict(sorted(collections.Counter(r["review_status"] for r in ordered).items())),
        "query_language_counts": dict(sorted(query_counts.items())),
        "approved_sources": 0,
    }
    return {"schema_version": 1, "groups": ordered}, summary

def write_json(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    # Exclusive creation avoids replacing prior manually reviewed registries.
    with path.open("x", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)
        f.write("\n")

def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--input", nargs="+", required=True, type=Path)
    p.add_argument("--private-output", type=Path, help="Local only: not inside public repository")
    p.add_argument("--summary", type=Path, required=True, help="Aggregate counts only")
    args = p.parse_args(argv)
    try:
        if args.private_output and (args.private_output.resolve() == args.summary.resolve()
                                    or args.private_output.resolve().is_relative_to(ROOT)):
            raise ValueError("Private output must be separate and outside repository")
        outputs = [args.summary] + ([args.private_output] if args.private_output else [])
        if any(path.exists() for path in outputs):
            raise ValueError("Output already exists; choose new filename(s)")
        keywords = json.loads(KEYWORDS.read_text(encoding="utf-8"))["languages"]
        registry, summary = build_registry(
            [json.loads(path.read_text(encoding="utf-8-sig")) for path in args.input], keywords)
        if args.private_output:
            write_json(args.private_output, registry)
        write_json(args.summary, summary)
        print(json.dumps(summary, ensure_ascii=False))
        return 0
    except (OSError, ValueError, KeyError) as exc:
        # No raw record contents are echoed to workflow logs.
        print("Source discovery failed:", type(exc).__name__, file=sys.stderr)
        return 1

if __name__ == "__main__":
    raise SystemExit(main())
