"""
Migration OSINT Monitor
Bot & Coordination Analysis V3

Read-only coordination signal detection.
Coordination signals do not constitute proof of bot activity.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import sqlite3
import unicodedata

from collections import Counter, defaultdict, deque
from datetime import datetime, timedelta, timezone
from pathlib import Path
from itertools import combinations


# ==========================================================
# PATHS AND SETTINGS
# ==========================================================

ROOT = Path(__file__).resolve().parents[1]

DEFAULT_DB = (
    ROOT / "database" / "migration_osint_monitor.db"
)

DEFAULT_OUTPUT = ROOT / "bot-coordination.json"

URL_RE = re.compile(r"https?://\S+", re.I)
SPACE_RE = re.compile(r"\s+")


# ==========================================================
# TIMESTAMP NORMALIZATION
# ==========================================================

def as_utc(value):

    if not value:
        return None

    try:
        date = datetime.fromisoformat(
            str(value).strip().replace("Z", "+00:00")
        )

        if date.tzinfo is None:
            return date.replace(tzinfo=timezone.utc)

        return date.astimezone(timezone.utc)

    except (ValueError, TypeError):
        return None


# ==========================================================
# TEXT NORMALIZATION
# ==========================================================

def normalize(text):

    text = unicodedata.normalize(
        "NFKC", str(text or "")
    ).casefold()

    text = URL_RE.sub(" ", text)

    text = re.sub(
        r"[^\w\s]",
        " ",
        text,
        flags=re.UNICODE
    )

    return SPACE_RE.sub(" ", text).strip()


# ==========================================================
# AUTHOR IDENTIFICATION
# ==========================================================

def author_key(row):

    source = str(
        row.get("source") or ""
    ).strip().casefold()

    author = str(
        row.get("author") or ""
    ).strip().casefold()

    invalid_authors = {
        "unknown",
        "none",
        "n/a",
        "[deleted]",
        "[removed]",
        "-"
    }

    if not source or not author:
        return None

    if author in invalid_authors:
        return None

    # Identical usernames on different platforms
    # are not treated as the same person.

    return source, author


# ==========================================================
# DATABASE READER
# ==========================================================

def load_posts(db_path: Path, days: int = 30, as_of=None):

    if not db_path.is_file():
        raise FileNotFoundError(
            f"Database missing: {db_path}"
        )

    uri = f"{db_path.resolve().as_uri()}?mode=ro"

    connection = sqlite3.connect(uri, uri=True)

    try:
        connection.row_factory = sqlite3.Row

        columns = {
            row[1]
            for row in connection.execute(
                "PRAGMA table_info(collected_posts)"
            )
        }

        required = {
            "source",
            "source_post_id",
            "author",
            "text",
            "published_at",
            "url"
        }

        if not required.issubset(columns):
            raise ValueError(
                f"Missing columns: {sorted(required - columns)}"
            )

        rows = [
            dict(row)
            for row in connection.execute(
                """
                SELECT
                    source,
                    source_post_id,
                    author,
                    text,
                    published_at,
                    url
                FROM collected_posts
                """
            )
        ]

    finally:
        connection.close()

    valid_dates = [
        as_utc(row.get("published_at"))
        for row in rows
    ]

    reference = as_of or max(
        (
            date for date in valid_dates
            if date is not None
        ),
        default=datetime.now(timezone.utc)
    )

    cutoff = reference - timedelta(days=days)

    filtered = []

    for row in rows:

        date = as_utc(row.get("published_at"))

        if date and cutoff <= date <= reference:

            row["_date"] = date

            filtered.append(row)

    return filtered, reference


# ==========================================================
# COORDINATION ANALYSIS
# ==========================================================

def similar_text_signals(prepared, window, threshold=0.85):
    """Exact Jaccard similarity of character trigrams; distinct authors.

    Inverted index limits comparisons to active posts sharing a trigram.
    Counts post pairs, not events or confirmed bots.
    """
    if not 0 < threshold <= 1:
        raise ValueError("Similarity threshold must be in (0, 1]")
    active = deque()
    index = defaultdict(set)
    records = {}
    counts = Counter()
    daily = Counter()
    total = cross = comparisons = 0
    for i, item in enumerate(sorted(prepared, key=lambda x: x['time'])):
        while active and item['time'] - records[active[0]][0]['time'] > window:
            old = active.popleft()
            _, grams = records.pop(old)
            for gram in grams:
                index[gram].discard(old)
                if not index[gram]:
                    del index[gram]
        text = item['norm']
        grams = {text[j:j+3] for j in range(len(text)-2)}
        if not grams:
            continue
        overlaps = Counter()
        for gram in grams:
            overlaps.update(index.get(gram, ()))
        for other_id, overlap in overlaps.items():
            other, other_grams = records[other_id]
            if item['author'] == other['author'] or item['hash'] == other['hash']:
                continue
            comparisons += 1
            similarity = overlap / (len(grams) + len(other_grams) - overlap)
            if similarity < threshold:
                continue
            total += 1
            platforms = {item['author'][0], other['author'][0]}
            cross += len(platforms) > 1
            counts.update(p.upper() for p in platforms)
            daily[item['time'].date().isoformat()] += 1
        records[i] = (item, grams)
        active.append(i)
        for gram in grams:
            index[gram].add(i)
    return {
        'method': 'Character trigram set Jaccard similarity; nonidentical normalized texts, distinct platform-scoped authors, within the configured time window.',
        'threshold': threshold,
        'minimum_distinct_authors': 2,
        'matching_post_pairs': total,
        'cross_platform_post_pairs': cross,
        'candidate_comparisons': comparisons,
        'platform_pair_counts': dict(sorted(counts.items())),
        'daily_pair_counts': dict(sorted(daily.items())),
        'limitations': ['Pairs are not unique events or bots.', 'Shared news and quotations may match.', 'Not semantic or multilingual paraphrase detection.', 'No author identifiers exported.'],
    }


def analyze(
    rows,
    window_minutes=60,
    min_chars=45,
    min_authors=3,
    sample_limit=5,
    reference=None,
    similarity_threshold=0.85
):

    if (
        window_minutes < 1
        or min_authors < 2
        or min_chars < 1
    ):
        raise ValueError("Invalid analysis thresholds")

    prepared = []

    excluded = Counter()

    for row in rows:

        timestamp = (
            row.get("_date")
            or as_utc(row.get("published_at"))
        )

        author = author_key(row)

        content = normalize(row.get("text"))

        if not timestamp:
            excluded["missing_timestamp"] += 1
            continue

        if not author:
            excluded["missing_author"] += 1
            continue

        if len(content) < min_chars:
            excluded["short_text"] += 1
            continue

        prepared.append({
            "row": row,
            "time": timestamp,
            "author": author,
            "norm": content,
            "hash": hashlib.sha256(
                content.encode("utf-8")
            ).hexdigest()
        })

    # Group identical normalized texts.

    groups = defaultdict(list)

    for item in prepared:
        groups[item["hash"]].append(item)

    events = []
    pair_contents = defaultdict(set)
    pair_events = Counter()

    window = timedelta(minutes=window_minutes)

    for key, items in groups.items():

        items.sort(key=lambda item: item["time"])

        if len({
            item["author"] for item in items
        }) < min_authors:
            continue

        left = 0

        while left < len(items):

            start = items[left]

            end = left

            while (
                end < len(items)
                and items[end]["time"] - start["time"] <= window
            ):
                end += 1

            candidates = items[left:end]

            authors = {
                item["author"]
                for item in candidates
            }

            if len(authors) < min_authors:
                left += 1
                continue

            platforms = sorted({
                author[0]
                for author in authors
            })

            for pair in combinations(sorted(authors), 2):
                pair_contents[pair].add(key)
                pair_events[pair] += 1

            events.append({

                "indicator":
                    "IDENTICAL_TEXT_MULTI_AUTHOR_WINDOW",

                "text_hash": key[:20],

                "start_at":
                    candidates[0]["time"].isoformat(),

                "end_at":
                    candidates[-1]["time"].isoformat(),

                "post_count": len(candidates),

                "distinct_authors": len(authors),

                "platforms": platforms,

                "cross_platform": len(platforms) > 1,

                "evidence": [

                    {
                        "source":
                            item["row"].get("source"),

                        "url":
                            item["row"].get("url"),

                        "published_at":
                            item["time"].isoformat()
                    }

                    for item in candidates[:sample_limit]

                ]

            })

            # Prevent overlapping windows from inflating
            # the number of detected signals.

            left = end

    events.sort(
        key=lambda event: (
            -event["distinct_authors"],
            -event["post_count"],
            event["start_at"]
        )
    )

    platform_counts = Counter(
        str(row.get("source") or "UNKNOWN")
        for row in rows
    )

    analyzed_platform_counts = Counter(
        item["author"][0].upper()
        for item in prepared
    )

    signal_platform_counts = Counter()

    daily_signals = Counter()

    for event in events:

        for platform in event["platforms"]:

            signal_platform_counts[
                platform.upper()
            ] += 1

        daily_signals[
            event["start_at"][:10]
        ] += 1

    recurring = []
    for pair, hashes in pair_contents.items():
        if len(hashes) < 2:
            continue
        recurring.append({
            "platforms": sorted({a[0] for a in pair}),
            "distinct_contents": len(hashes),
            "shared_events": pair_events[pair],
            "cross_platform": pair[0][0] != pair[1][0],
        })
    recurring.sort(key=lambda x: (-x["distinct_contents"], -x["shared_events"], x["platforms"]))

    return {

        "schema_version": "1.0",
        "analysis_version": "3.0",
        "similar_text_coordination": similar_text_signals(prepared, window, similarity_threshold),
        "recurring_coordination": {
            "minimum_distinct_contents": 2,
            "pair_count": len(recurring),
            "cross_platform_pair_count": sum(x["cross_platform"] for x in recurring),
            "pair_distribution": dict(sorted(Counter(x["distinct_contents"] for x in recurring).items())),
            "top_pair_patterns": recurring[:100],
            "exported_pair_patterns": min(len(recurring), 100),
            "method": "Distinct normalized texts shared in detected windows by the same platform-scoped author pair; identifiers omitted.",
        },

        "generated_at":
            datetime.now(timezone.utc).isoformat(),

        "reference_at":
            reference.isoformat() if reference else None,

        "status":
            "SIGNALS_ONLY_NOT_BOT_PROOF",

        "method": (
            "Identical normalized text among "
            f"at least {min_authors} distinct authors "
            f"within a {window_minutes}-minute window."
        ),

        "parameters": {
            "window_minutes": window_minutes,
            "min_chars": min_chars,
            "min_authors": min_authors
        },

        "total_posts": len(rows),

        "analyzed_posts": len(prepared),

        "excluded_posts": dict(excluded),

        "distinct_authors": len({
            item["author"]
            for item in prepared
        }),

        "coordination_signal_groups": len(events),

        "cross_platform_signals": sum(
            event["cross_platform"]
            for event in events
        ),

        "platform_counts":
            dict(sorted(platform_counts.items())),

        "analyzed_platform_counts":
            dict(sorted(analyzed_platform_counts.items())),

        "signal_platform_counts":
            dict(sorted(signal_platform_counts.items())),

        "daily_signals": [

            {
                "date": date,
                "count": count
            }

            for date, count in sorted(
                daily_signals.items()
            )

        ],

        "limitations": [

            "Identical content can result from legitimate "
            "news syndication, quotation or advocacy.",

            "No profile-level bot probability or attribution.",

            "No cross-platform identity matching.",

            "Posts without author, timestamp or sufficient "
            "text are excluded.",

            "The analysis covers collected posts only, "
            "not the entire platform.",

            "Telegram channel names may represent publishers "
            "rather than individual users."

        ],

        "signals": events[:100]

    }


# ==========================================================
# JSON EXPORT
# ==========================================================

def save_export(result, output_path):

    output_path.parent.mkdir(
        parents=True,
        exist_ok=True
    )

    temp = output_path.with_suffix(".json.tmp")

    try:

        temp.write_text(
            json.dumps(
                result,
                ensure_ascii=False,
                indent=2
            ),
            encoding="utf-8"
        )

        temp.replace(output_path)

    finally:

        temp.unlink(missing_ok=True)


# ==========================================================
# MAIN
# ==========================================================

def main(argv=None):

    parser = argparse.ArgumentParser(
        description="Bot and coordination signal monitor"
    )

    parser.add_argument(
        "--db",
        type=Path,
        default=DEFAULT_DB
    )

    parser.add_argument(
        "--output",
        type=Path,
        default=DEFAULT_OUTPUT
    )

    parser.add_argument(
        "--days",
        type=int,
        default=30
    )

    parser.add_argument(
        "--window-minutes",
        type=int,
        default=60
    )

    parser.add_argument(
        "--min-authors",
        type=int,
        default=3
    )

    parser.add_argument("--similarity-threshold", type=float, default=0.85)

    args = parser.parse_args(argv)
    if not 0 < args.similarity_threshold <= 1:
        parser.error("--similarity-threshold must be in (0, 1]")

    if args.days < 1:
        parser.error("--days must be positive")

    rows, reference = load_posts(
        args.db,
        args.days
    )

    result = analyze(
        rows,
        window_minutes=args.window_minutes,
        min_authors=args.min_authors,
        reference=reference,
        similarity_threshold=args.similarity_threshold
    )

    save_export(result, args.output)

    print("=" * 60)
    print("MIGRATION OSINT - BOT COORDINATION ANALYSIS")
    print("=" * 60)

    print(f"Collected posts: {result['total_posts']}")
    print(f"Analyzed posts: {result['analyzed_posts']}")
    print(f"Distinct authors: {result['distinct_authors']}")
    print(f"Signals: {result['coordination_signal_groups']}")
    print(f"Cross-platform: {result['cross_platform_signals']}")
    print(f"Recurring pairs: {result['recurring_coordination']['pair_count']}")
    print(f"Similar text pairs: {result['similar_text_coordination']['matching_post_pairs']}")
    print(f"Output: {args.output}")

    return result


if __name__ == "__main__":
    main()

