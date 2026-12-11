"""
Migration OSINT Monitor
Bot & Coordination Analysis V11.0
V12 Dashboard - Full History Support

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
from html import unescape
from urllib.parse import urlsplit, urlunsplit, parse_qsl, urlencode
from statistics import median, pstdev


# ==========================================================
# PATHS AND SETTINGS
# ==========================================================

ROOT = Path(__file__).resolve().parents[1]

DEFAULT_DB = ROOT / "database" / "migration_osint_monitor.db"

DEFAULT_OUTPUT = ROOT / "bot-coordination.json"

ANALYSIS_VERSION = "11.0"
SCHEMA_VERSION = "1.0"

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

    return source, author


# ==========================================================
# DATABASE READER
# FULL HISTORY SUPPORT
# ==========================================================

def load_posts(db_path: Path, days: int = 0, as_of=None, start_date=None):

    db_path = Path(db_path)

    if days < 0:
        raise ValueError("Days cannot be negative.")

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

    # Optional lower bound shared with regional intelligence.
    if start_date is not None:
        start = as_utc(start_date)
        if start is None:
            raise ValueError("Invalid start date")
        if as_of is None:
            reference = min(reference, datetime.now(timezone.utc))
    else:
        start = datetime.min.replace(tzinfo=timezone.utc)

    # days = 0 means the complete available history.

    cutoff = (
        reference - timedelta(days=days)
        if days > 0
        else datetime.min.replace(tzinfo=timezone.utc)
    )

    cutoff = max(cutoff, start)

    filtered = []

    for row in rows:

        date = as_utc(row.get("published_at"))

        if date and cutoff <= date <= reference:

            row["_date"] = date

            filtered.append(row)

    return filtered, reference


# ==========================================================
# URL VALIDATION - V7.1
# ==========================================================

def canonical_url(raw):

    try:

        raw = unescape(
            str(raw or "")
        ).strip().rstrip(".,;!?)]}>\"'")

        if any(c.isspace() for c in raw):
            return None

        u = urlsplit(raw)

        if (
            u.scheme not in ("http", "https")
            or u.username is not None
            or u.password is not None
        ):
            return None

        host = (
            (u.hostname or "")
            .lower()
            .rstrip(".")
            .encode("idna")
            .decode("ascii")
        )

        if host.startswith("www."):
            host = host[4:]

        labels = host.split(".")

        if (
            len(labels) < 2
            or len(host) > 253
            or not all(
                re.fullmatch(
                    r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?",
                    x
                )
                for x in labels
            )
        ):
            return None

        if not re.fullmatch(
            r"(?:[a-z]{2,63}|xn--[a-z0-9-]{2,59})",
            labels[-1]
        ):
            return None

        shorteners = {
            "t.co",
            "bit.ly",
            "tinyurl.com",
            "ow.ly",
            "buff.ly",
            "goo.gl",
            "is.gd",
            "cutt.ly",
            "rb.gy",
            "shorturl.at",
            "lnkd.in"
        }

        if host in shorteners:
            return None

        tracking = {
            "fbclid",
            "gclid",
            "dclid",
            "msclkid",
            "mc_cid",
            "mc_eid",
            "igshid",
            "yclid",
            "_hsenc",
            "_hsmi"
        }

        query = urlencode(
            sorted(
                (k, v)
                for k, v in parse_qsl(
                    u.query,
                    keep_blank_values=True
                )
                if not k.lower().startswith("utm_")
                and k.lower() not in tracking
            )
        )

        port = u.port

        netloc = host + (
            f":{port}"
            if port is not None
            and (u.scheme, port) not in {
                ("http", 80),
                ("https", 443)
            }
            else ""
        )

        return urlunsplit(
            (
                "https",
                netloc,
                u.path or "/",
                query,
                ""
            )
        )

    except (ValueError, UnicodeError, TypeError):

        return None


def extract_embedded_urls(text):

    raw = re.findall(
        r"https?://[^\s<>\"']+",
        unescape(str(text or "")),
        re.I
    )

    values = [
        canonical_url(x)
        for x in raw
    ]

    return (
        {x for x in values if x},
        len(raw),
        values.count(None)
    )


# ==========================================================
# PREPARE POSTS
# ==========================================================

def prepare_posts(rows, min_chars=45):

    out = []

    for row in rows:

        author = author_key(row)

        timestamp = (
            row.get("_date")
            or as_utc(row.get("published_at"))
        )

        normalized = normalize(row.get("text"))

        if (
            author
            and timestamp
            and len(normalized) >= min_chars
        ):

            out.append({

                "author": author,

                "time": timestamp,

                "norm": normalized,

                "hash": hashlib.sha256(
                    normalized.encode("utf-8")
                ).hexdigest(),

                "row": row

            })

    return sorted(
        out,
        key=lambda x: x["time"]
    )


# ==========================================================
# SIMILAR TEXT COORDINATION - V3
# ==========================================================

def similar_text_signals(
    prepared,
    window,
    threshold=0.85
):

    if not 0 < threshold <= 1:

        raise ValueError(
            "Similarity threshold must be in (0, 1]"
        )

    active = deque()
    index = defaultdict(set)
    records = {}

    counts = Counter()
    daily = Counter()

    total = 0
    cross = 0
    comparisons = 0

    for i, item in enumerate(
        sorted(prepared, key=lambda x: x["time"])
    ):

        while (
            active
            and item["time"]
            - records[active[0]][0]["time"]
            > window
        ):

            old = active.popleft()

            _, grams = records.pop(old)

            for gram in grams:

                index[gram].discard(old)

                if not index[gram]:
                    del index[gram]

        text = item["norm"]

        grams = {
            text[j:j + 3]
            for j in range(len(text) - 2)
        }

        if not grams:
            continue

        overlaps = Counter()

        for gram in grams:

            overlaps.update(
                index.get(gram, ())
            )

        for other_id, overlap in overlaps.items():

            other, other_grams = records[other_id]

            if (
                item["author"] == other["author"]
                or item["hash"] == other["hash"]
            ):
                continue

            comparisons += 1

            similarity = overlap / (
                len(grams)
                + len(other_grams)
                - overlap
            )

            if similarity < threshold:
                continue

            total += 1

            platforms = {
                item["author"][0],
                other["author"][0]
            }

            cross += len(platforms) > 1

            counts.update(
                p.upper()
                for p in platforms
            )

            daily[
                item["time"].date().isoformat()
            ] += 1

        records[i] = (item, grams)

        active.append(i)

        for gram in grams:
            index[gram].add(i)

    return {

        "method": (
            "Character trigram set Jaccard similarity; "
            "nonidentical normalized texts, distinct "
            "platform-scoped authors, within the "
            "configured time window."
        ),

        "threshold": threshold,

        "minimum_distinct_authors": 2,

        "matching_post_pairs": total,

        "cross_platform_post_pairs": cross,

        "candidate_comparisons": comparisons,

        "platform_pair_counts": dict(
            sorted(counts.items())
        ),

        "daily_pair_counts": dict(
            sorted(daily.items())
        ),

        "limitations": [

            "Pairs are not unique events or bots.",

            "Shared news and quotations may match.",

            "Not semantic or multilingual paraphrase detection.",

            "No author identifiers exported."

        ]

    }


# ==========================================================
# ADVANCED ANALYSIS - V4 TO V7.1
# ==========================================================

def advanced_analysis(
    rows,
    prepared,
    window,
    pair_contents,
    similarity_threshold
):

    links = defaultdict(list)

    activity = defaultdict(list)

    edges = defaultdict(
        lambda: {

            "exact": set(),
            "urls": set(),
            "lags": [],
            "first": Counter()

        }
    )

    raw_count = 0
    rejected_count = 0
    own_count = 0

    for row in rows:

        author = author_key(row)

        timestamp = (
            row.get("_date")
            or as_utc(row.get("published_at"))
        )

        if not author or not timestamp:
            continue

        activity[author].append(timestamp)

        own = canonical_url(row.get("url"))

        urls, raw, rejected = extract_embedded_urls(
            row.get("text")
        )

        raw_count += raw
        rejected_count += rejected
        own_count += int(own in urls)

        for link in urls - {own}:

            links[link].append(
                (timestamp, author)
            )

    domains = Counter()

    url_events = 0
    cross = 0

    daily = Counter()

    for link, items in links.items():

        items.sort()

        left = 0

        while left < len(items):

            end = left + 1

            while (
                end < len(items)
                and items[end][0]
                - items[left][0] <= window
            ):

                end += 1

            first = {}

            for timestamp, author in items[left:end]:

                first.setdefault(
                    author,
                    timestamp
                )

            if len(first) < 2:

                left += 1
                continue

            url_events += 1

            cross += len({
                a[0] for a in first
            }) > 1

            domains[
                urlsplit(link).hostname
            ] += 1

            daily[
                items[left][0].date().isoformat()
            ] += 1

            for a, b in combinations(
                sorted(first),
                2
            ):

                edge = edges[a, b]

                edge["urls"].add(link)

                edge["lags"].append(
                    abs(
                        (
                            first[a] - first[b]
                        ).total_seconds()
                    )
                )

                if first[a] != first[b]:

                    edge["first"][
                        a if first[a] < first[b] else b
                    ] += 1

            left = end

    for pair, hashes in pair_contents.items():

        edges[pair]["exact"].update(hashes)

    by_hash = defaultdict(list)

    for item in prepared:

        by_hash[item["hash"]].append(item)

    for content_hash, items in by_hash.items():

        items.sort(key=lambda x: x["time"])

        for i, a in enumerate(items):

            for j in range(i + 1, len(items)):

                b = items[j]

                lag = (
                    b["time"] - a["time"]
                ).total_seconds()

                if lag > window.total_seconds():
                    break

                pair = tuple(
                    sorted(
                        (
                            a["author"],
                            b["author"]
                        )
                    )
                )

                if (
                    pair[0] == pair[1]
                    or content_hash not in
                    pair_contents.get(pair, ())
                ):
                    continue

                edge = edges[pair]

                edge["lags"].append(lag)

                if lag:

                    edge["first"][
                        a["author"]
                    ] += 1

    graph = defaultdict(set)

    patterns = []

    for (a, b), edge in edges.items():

        n = len(edge["exact"])
        m = len(edge["urls"])

        if n < 2 and m < 2 and not (n and m):
            continue

        graph[a].add(b)
        graph[b].add(a)

        lag = (
            median(edge["lags"])
            if edge["lags"]
            else None
        )

        score = min(

            100,

            min(40, 10 * n)
            + min(40, 10 * m)
            + (10 if n and m else 0)
            + (
                10
                if lag is not None and lag <= 300
                else 0
            )

        )

        patterns.append({

            "platforms": sorted({a[0], b[0]}),

            "distinct_exact_texts": n,

            "distinct_shared_urls": m,

            "median_lag_seconds": lag,

            "timing_observations": len(
                edge["lags"]
            ),

            "leading_share": (

                round(
                    max(edge["first"].values())
                    / sum(edge["first"].values()),
                    3
                )

                if edge["first"]
                else None

            ),

            "priority_score": score

        })

    patterns.sort(
        key=lambda x: (

            -x["priority_score"],

            -x["distinct_exact_texts"],

            -x["distinct_shared_urls"],

            x["platforms"]

        )
    )

    seen = set()
    sizes = []

    for node in graph:

        if node in seen:
            continue

        stack = [node]

        seen.add(node)

        size = 0

        while stack:

            current = stack.pop()

            size += 1

            for nxt in graph[current] - seen:

                seen.add(nxt)

                stack.append(nxt)

        sizes.append(size)

    frequencies = defaultdict(list)

    for author, times in activity.items():

        frequencies[
            author[0]
        ].append(len(times))

    return {

        "url_coordination": {

            "url_validation": {

                "version": "7.1",

                "raw_url_occurrences": raw_count,

                "accepted_url_occurrences":
                    raw_count - rejected_count,

                "rejected_url_occurrences":
                    rejected_count,

                "own_url_exclusions": own_count,

                "rejection_rate_percent": (

                    round(
                        100 * rejected_count / raw_count,
                        2
                    )

                    if raw_count
                    else 0

                )

            },

            "distinct_embedded_urls": len(links),

            "shared_url_windows": url_events,

            "cross_platform_windows": cross,

            "top_domains": dict(
                domains.most_common(30)
            ),

            "daily_windows": dict(
                sorted(daily.items())
            ),

            "method": (
                "Embedded HTTP URLs only; "
                "tracking parameters removed; "
                "short links not resolved; "
                "minimum two authors."
            )

        },

        "temporal_activity": {

            "platforms": {

                platform: {

                    "authors": len(values),

                    "median_collected_posts_per_author":
                        median(values),

                    "max_collected_posts_per_author":
                        max(values)

                }

                for platform, values
                in sorted(frequencies.items())

            },

            "method": (
                "Observed sample counts, "
                "not full account activity."
            )

        },

        "priority_network": {

            "edge_count": len(patterns),

            "node_count": len(graph),

            "component_count": len(sizes),

            "component_sizes": sorted(
                sizes,
                reverse=True
            ),

            "top_patterns": patterns[:100],

            "score_method": (
                "10 per distinct exact text and URL, "
                "capped at 40 each; 10 for both types; "
                "10 for median lag <=300 seconds. "
                "Heuristic, not calibrated; "
                "correlated indicators possible. "
                "Similar-text matches remain separate."
            ),

            "limitations": [

                "Shared news sources may produce matches.",

                "Timing observations can repeat across "
                "text and URL indicators.",

                "No author identifiers or graph adjacency exported.",

                "URL extraction limited to stored text; "
                "no redirect resolution."

            ]

        }

    }


# ==========================================================
# CORE EXACT TEXT COORDINATION
# ==========================================================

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

        raise ValueError(
            "Invalid analysis thresholds"
        )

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

    groups = defaultdict(list)

    for item in prepared:

        groups[item["hash"]].append(item)

    events = []

    pair_contents = defaultdict(set)

    pair_events = Counter()

    window = timedelta(minutes=window_minutes)

    for key, items in groups.items():

        items.sort(
            key=lambda item: item["time"]
        )

        if len({

            item["author"]
            for item in items

        }) < min_authors:

            continue

        left = 0

        while left < len(items):

            start = items[left]

            end = left

            while (

                end < len(items)

                and items[end]["time"]
                - start["time"] <= window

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

            for pair in combinations(
                sorted(authors),
                2
            ):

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

            "platforms": sorted({
                a[0] for a in pair
            }),

            "distinct_contents": len(hashes),

            "shared_events": pair_events[pair],

            "cross_platform":
                pair[0][0] != pair[1][0]

        })

    recurring.sort(

        key=lambda x: (

            -x["distinct_contents"],

            -x["shared_events"],

            x["platforms"]

        )

    )

    return {

        "schema_version": SCHEMA_VERSION,

        "analysis_version": ANALYSIS_VERSION,

        **advanced_analysis(

            rows,

            prepared,

            window,

            pair_contents,

            similarity_threshold

        ),

        "similar_text_coordination":
            similar_text_signals(

                prepared,

                window,

                similarity_threshold

            ),

        "recurring_coordination": {

            "minimum_distinct_contents": 2,

            "pair_count": len(recurring),

            "cross_platform_pair_count": sum(

                x["cross_platform"]
                for x in recurring

            ),

            "pair_distribution": dict(

                sorted(

                    Counter(

                        x["distinct_contents"]
                        for x in recurring

                    ).items()

                )

            ),

            "top_pair_patterns": recurring[:100],

            "exported_pair_patterns":
                min(len(recurring), 100),

            "method": (
                "Distinct normalized texts shared in "
                "detected windows by the same "
                "platform-scoped author pair; "
                "identifiers omitted."
            )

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
# V8 - EXTENDED NETWORK ANALYSIS
# ==========================================================

def extended_network(

    prepared,

    window_minutes=120,

    similarity_threshold=0.85

):

    window = timedelta(
        minutes=window_minutes
    )

    active = deque()

    index = defaultdict(set)

    records = {}

    edges = defaultdict(

        lambda: dict(

            exact=set(),

            similar=set(),

            urls=set(),

            dates=set(),

            lags=[]

        )

    )

    daily = Counter()

    for i, item in enumerate(prepared):

        while (

            active

            and item["time"]
            - records[active[0]][0]["time"]
            > window

        ):

            old = active.popleft()

            _, grams = records.pop(old)

            for gram in grams:

                index[gram].discard(old)

                if not index[gram]:

                    del index[gram]

        normalized = item["norm"]

        grams = {

            normalized[j:j + 3]

            for j in range(len(normalized) - 2)

        }

        overlap = Counter()

        for gram in grams:

            overlap.update(
                index.get(gram, ())
            )

        for j, count in overlap.items():

            other, other_grams = records[j]

            if item["author"] == other["author"]:
                continue

            similarity = count / (

                len(grams)
                + len(other_grams)
                - count

            )

            if similarity < similarity_threshold:
                continue

            pair = tuple(

                sorted((

                    item["author"],

                    other["author"]

                ))

            )

            edge = edges[pair]

            h = item["hash"]

            oh = other["hash"]

            if h == oh:

                edge["exact"].add(h)

            else:

                edge["similar"].add(

                    tuple(sorted((h, oh)))

                )

            day = item["time"].date().isoformat()

            edge["dates"].add(day)

            daily[day] += 1

            edge["lags"].append(

                (

                    item["time"]
                    - other["time"]

                ).total_seconds()

            )

        records[i] = (item, grams)

        active.append(i)

        for gram in grams:

            index[gram].add(i)

    links = defaultdict(list)

    for item in prepared:

        urls, _, _ = extract_embedded_urls(
            item["row"].get("text")
        )

        urls.discard(

            canonical_url(
                item["row"].get("url")
            )

        )

        for url in urls:

            links[url].append((

                item["time"],

                item["author"]

            ))

    for url, items in links.items():

        items.sort()

        for i, (timestamp, a) in enumerate(items):

            for j in range(i + 1, len(items)):

                other_time, b = items[j]

                if other_time - timestamp > window:
                    break

                if a == b:
                    continue

                edge = edges[

                    tuple(sorted((a, b)))

                ]

                edge["urls"].add(url)

                edge["dates"].add(

                    other_time.date().isoformat()

                )

    graph = defaultdict(set)

    patterns = []

    platforms = Counter()

    for (a, b), edge in edges.items():

        n = len(edge["exact"])

        m = len(edge["similar"])

        u = len(edge["urls"])

        if (

            len(edge["dates"]) < 2

            or max(n, m, u) < 2

        ):

            continue

        graph[a].add(b)

        graph[b].add(a)

        platform_list = sorted({

            a[0], b[0]

        })

        platforms.update(platform_list)

        patterns.append({

            "platforms": platform_list,

            "exact_texts": n,

            "similar_text_pairs": m,

            "shared_urls": u,

            "active_days": len(edge["dates"]),

            "median_lag_seconds": (

                median(edge["lags"])

                if edge["lags"]

                else None

            ),

            "cross_platform": a[0] != b[0]

        })

    seen = set()

    sizes = []

    for node in graph:

        if node in seen:
            continue

        stack = [node]

        seen.add(node)

        size = 0

        while stack:

            current = stack.pop()

            size += 1

            for nxt in graph[current] - seen:

                seen.add(nxt)

                stack.append(nxt)

        sizes.append(size)

    patterns.sort(

        key=lambda p: (

            -p["active_days"],

            -p["exact_texts"],

            -p["similar_text_pairs"],

            -p["shared_urls"],

            p["platforms"]

        )

    )

    return {

        "candidate_author_pairs": len(edges),

        "edge_count": len(patterns),

        "node_count": len(graph),

        "component_count": len(sizes),

        "component_sizes": sorted(
            sizes,
            reverse=True
        ),

        "largest_component": max(
            sizes,
            default=0
        ),

        "cross_platform_edges": sum(

            p["cross_platform"]
            for p in patterns

        ),

        "platform_edges": dict(platforms),

        "daily_text_pair_observations": dict(
            sorted(daily.items())
        ),

        "top_patterns": patterns[:100],

        "minimum_active_days": 2,

        "method": (
            "Repeated matching content across distinct "
            "days; exploratory, not proof of collaboration."
        )

    }


# ==========================================================
# V9 - BEHAVIOR ANALYSIS
# ==========================================================

def behavior_analysis(rows):

    activity = defaultdict(list)

    hourly = defaultdict(Counter)

    results = defaultdict(

        lambda: dict(

            observed_authors=0,

            eligible_authors=0,

            regular_interval_patterns=0,

            high_volume_patterns=0,

            burst_patterns=0

        )

    )

    for row in rows:

        author = author_key(row)

        timestamp = (

            row.get("_date")

            or as_utc(row.get("published_at"))

        )

        if author and timestamp:

            activity[author].append(timestamp)

            hourly[author[0]][timestamp.hour] += 1

    for author, times in activity.items():

        result = results[author[0]]

        result["observed_authors"] += 1

        times.sort()

        if len(times) < 10:
            continue

        result["eligible_authors"] += 1

        intervals = [

            (y - x).total_seconds()

            for x, y in zip(times, times[1:])

        ]

        positive = [

            x for x in intervals

            if x > 0

        ]

        if (

            len(positive) >= 9

            and pstdev(positive)
            / (sum(positive) / len(positive))
            <= 0.15

        ):

            result["regular_interval_patterns"] += 1

        daily_counts = Counter(

            t.date()

            for t in times

        )

        if max(daily_counts.values()) >= 30:

            result["high_volume_patterns"] += 1

        left = 0

        burst = 0

        for right, timestamp in enumerate(times):

            while (

                timestamp - times[left]

                > timedelta(minutes=10)

            ):

                left += 1

            burst = max(

                burst,

                right - left + 1

            )

        if burst >= 10:

            result["burst_patterns"] += 1

    return {

        "platforms": dict(results),

        "hourly_activity_utc": {

            platform: {

                str(hour): counts[hour]

                for hour in range(24)

            }

            for platform, counts in hourly.items()

        },

        "parameters": {

            "minimum_observed_posts": 10,

            "regularity_cv_threshold": 0.15,

            "high_volume_daily_threshold": 30,

            "burst_minutes": 10,

            "burst_post_threshold": 10

        },

        "limitations": [

            "Observed sample only; legitimate "
            "scheduled publishers may match."

        ]

    }


# ==========================================================
# V10 - MULTILINGUAL NARRATIVE ANALYSIS
# ==========================================================

TOPICS = {

    "migration_routes": [

        "migration route",

        "ruta migratoria",

        "route migratoire",

        "migrációs útvonal",

        "canary islands",

        "canarias",

        "ceuta",

        "melilla",

        "lampedusa",

        "mediterranean",

        "طريق الهجرة"

    ],

    "border_security": [

        "border security",

        "border crossing",

        "border control",

        "frontera",

        "contrôle aux frontières",

        "határvédelem",

        "határátlépés",

        "مراقبة الحدود"

    ],

    "human_smuggling": [

        "human smuggling",

        "migrant smuggling",

        "people smugglers",

        "passeurs",

        "tráfico de migrantes",

        "embercsempészet",

        "تهريب المهاجرين"

    ],

    "migration_policy": [

        "migration policy",

        "immigration policy",

        "asylum policy",

        "deportation",

        "politique migratoire",

        "política migratoria",

        "migrációs politika",

        "kitoloncolás",

        "سياسة الهجرة"

    ],

    "humanitarian_situation": [

        "humanitarian crisis",

        "rescue operation",

        "refugee camp",

        "missing migrants",

        "crisis humanitaria",

        "crise humanitaire",

        "humanitárius válság",

        "أزمة إنسانية"

    ],

    "security_related": [

        "security threat",

        "terrorism",

        "organized crime",

        "violent incident",

        "amenaza de seguridad",

        "menace sécuritaire",

        "biztonsági fenyegetés",

        "تهديد أمني"

    ],

    "pro_migration_messaging": [

        "refugees welcome",

        "no human is illegal",

        "welcome refugees",

        "bienvenue aux réfugiés"

    ],

    "anti_migration_messaging": [

        "stop immigration",

        "stop illegal immigration",

        "close the borders",

        "stop migration",

        "állítsuk meg a migrációt"

    ],

    "verification_related": [

        "fake news",

        "disinformation",

        "misinformation",

        "fact check",

        "désinformation",

        "desinformación",

        "dezinformáció",

        "álhír"

    ]

}


TOPIC_RE = {

    key: re.compile(

        r"(?<!\w)(?:"

        + "|".join(

            re.escape(normalize(value))

            for value in values

        )

        + r")(?!\w)"

    )

    for key, values in TOPICS.items()

}


def narrative_analysis(prepared):

    counts = Counter()

    platforms = defaultdict(Counter)

    daily = defaultdict(Counter)

    categorized = 0

    for item in prepared:

        labels = [

            key

            for key, pattern in TOPIC_RE.items()

            if pattern.search(item["norm"])

        ]

        categorized += bool(labels)

        counts.update(labels)

        platforms[

            item["author"][0]

        ].update(labels)

        daily[

            item["time"].date().isoformat()

        ].update(labels)

    return {

        "analyzed_posts": len(prepared),

        "categorized_posts": categorized,

        "uncategorized_posts":
            len(prepared) - categorized,

        "topic_counts": dict(counts),

        "platform_topics": {

            key: dict(value)

            for key, value in platforms.items()

        },

        "daily_topics": {

            key: dict(value)

            for key, value in sorted(daily.items())

        },

        "method": (
            "Multilingual keyword-based "
            "multi-label classification"
        ),

        "limitations": [

            "Mentions do not establish endorsement "
            "or falsehood; incomplete language coverage."

        ]

    }


# ==========================================================
# V11 - HISTORICAL ANALYSIS
# ==========================================================

def historical_analysis(

    prepared,

    reference,

    window_minutes=120,

    min_authors=2

):

    groups = defaultdict(list)

    events = []

    window = timedelta(
        minutes=window_minutes
    )

    for item in prepared:

        groups[item["hash"]].append(item)

    for content_hash, items in groups.items():

        items.sort(

            key=lambda x: x["time"]

        )

        left = 0

        while left < len(items):

            end = left + 1

            while (

                end < len(items)

                and items[end]["time"]
                - items[left]["time"]
                <= window

            ):

                end += 1

            authors = {

                x["author"]

                for x in items[left:end]

            }

            if len(authors) < min_authors:

                left += 1

                continue

            events.append((

                items[left]["time"],

                content_hash

            ))

            left = end

    earliest = min(

        (x["time"] for x in prepared),

        default=None

    )

    periods = {}

    for days in (1, 7, 30, 90):

        start = reference - timedelta(days=days)

        previous_start = start - timedelta(days=days)

        current_posts = sum(

            start < x["time"] <= reference

            for x in prepared

        )

        previous_posts = sum(

            previous_start < x["time"] <= start

            for x in prepared

        )

        current = Counter(

            content_hash

            for timestamp, content_hash in events

            if start < timestamp <= reference

        )

        previous = Counter(

            content_hash

            for timestamp, content_hash in events

            if previous_start < timestamp <= start

        )

        current_signals = sum(current.values())

        previous_signals = sum(previous.values())

        current_rate = (

            1000 * current_signals / current_posts

            if current_posts

            else None

        )

        previous_rate = (

            1000 * previous_signals / previous_posts

            if previous_posts

            else None

        )

        comparison_available = bool(

            earliest

            and earliest <= previous_start

            and current_posts

            and previous_posts

        )

        common = (

            current.keys()

            & previous.keys()

        )

        periods[str(days)] = {

            "current_posts": current_posts,

            "previous_posts": previous_posts,

            "current_signals": current_signals,

            "previous_signals": previous_signals,

            "current_signals_per_1000_posts": (

                round(current_rate, 3)

                if current_rate is not None

                else None

            ),

            "previous_signals_per_1000_posts": (

                round(previous_rate, 3)

                if previous_rate is not None

                else None

            ),

            "comparison_available":
                comparison_available,

            "new_in_current_period": (

                len(
                    current.keys()
                    - previous.keys()
                )

                if comparison_available

                else None

            ),

            "recurring_patterns": (

                len(common)

                if comparison_available

                else None

            ),

            "strengthening_patterns": (

                sum(

                    current[key] / current_posts

                    > previous[key] / previous_posts

                    for key in common

                )

                if comparison_available

                else None

            ),

            "weakening_patterns": (

                sum(

                    current[key] / current_posts

                    < previous[key] / previous_posts

                    for key in common

                )

                if comparison_available

                else None

            ),

            "rate_change_percent": (

                round(

                    100
                    * (current_rate - previous_rate)
                    / previous_rate,

                    2

                )

                if comparison_available
                and previous_rate

                else None

            )

        }

    return {

        "reference_at": reference.isoformat(),

        "earliest_observed_post": (

            earliest.isoformat()

            if earliest

            else None

        ),

        "periods_days": periods,

        "method": (
            "Equal-length periods, exact text windows, "
            "volume normalized"
        ),

        "limitations": [

            "Observed date span does not prove continuous "
            "collection; new means absent from previous period."

        ]

    }


# ==========================================================
# V11 - COMBINED ANALYSIS
# ==========================================================

def analyze_v11(

    rows,

    reference,

    window_minutes=120,

    min_authors=2,

    similarity_threshold=0.85,

    history_rows=None

):

    result = analyze(

        rows,

        window_minutes=window_minutes,

        min_authors=min_authors,

        reference=reference,

        similarity_threshold=similarity_threshold

    )

    prepared = prepare_posts(rows)

    if history_rows is None or history_rows is rows:

        historical_prepared = prepared

    else:

        historical_prepared = prepare_posts(
            history_rows
        )

    result.update(

        extended_network=extended_network(

            prepared,

            window_minutes,

            similarity_threshold

        ),

        behavior_analysis=behavior_analysis(rows),

        narrative_analysis=narrative_analysis(prepared),

        historical_analysis=historical_analysis(

            historical_prepared,

            reference,

            window_minutes,

            min_authors

        )

    )

    return result


# ==========================================================
# V12 - FULL HISTORY METADATA
# ==========================================================

def add_period_metadata(

    result,

    rows,

    history_rows,

    reference,

    requested_days,

    similarity_threshold,
    start_date=None

):

    observed_dates = [

        row.get("_date")

        or as_utc(row.get("published_at"))

        for row in rows

    ]

    observed_dates = [

        date for date in observed_dates

        if date is not None

    ]

    earliest = min(

        observed_dates,

        default=None

    )

    latest = max(

        observed_dates,

        default=None

    )

    observed_days = (

        (latest.date() - earliest.date()).days + 1

        if earliest and latest

        else 0

    )

    mode = (

        "full_history"

        if requested_days == 0

        else "fixed_period"

    )

    if start_date is not None and requested_days == 0:
        mode = "since_start_date"

    result["parameters"].update({
        "start_date": start_date,

        "days": requested_days,

        "analysis_mode": mode,

        "similarity_threshold": similarity_threshold

    })

    result["analysis_period"] = {

        "mode": mode,
        "configured_start_date": start_date,

        "requested_days": (

            None

            if requested_days == 0

            else requested_days

        ),

        "start_at": (

            earliest.isoformat()

            if earliest

            else None

        ),

        "end_at": (

            latest.isoformat()

            if latest

            else None

        ),

        "reference_at": reference.isoformat(),

        "observed_days": observed_days,

        "selected_posts": len(rows),

        "historical_posts": len(history_rows),

        "continuous_coverage_confirmed": False

    }

    return result


# ==========================================================
# PUBLIC EXPORT PRIVACY
# ==========================================================

def prepare_public_export(result):

    # Remove direct post references and text fingerprints
    # from the public dashboard export.

    for signal in result.get("signals", []):

        signal.pop("evidence", None)

        signal.pop("text_hash", None)

    result["export_policy"] = {

        "public_dashboard": True,

        "author_identifiers_exported": False,

        "original_post_urls_exported": False,

        "original_post_text_exported": False,

        "text_hashes_exported": False,

        "aggregate_indicators_only": True

    }

    return result


# ==========================================================
# JSON EXPORT
# ==========================================================

def save_export(result, output_path):

    output_path = Path(output_path)

    output_path.parent.mkdir(

        parents=True,

        exist_ok=True

    )

    temp = output_path.with_suffix(
        ".json.tmp"
    )

    try:

        temp.write_text(

            json.dumps(

                result,

                ensure_ascii=False,

                indent=2,

                allow_nan=False

            ),

            encoding="utf-8"

        )

        temp.replace(output_path)

    finally:

        temp.unlink(missing_ok=True)


# ==========================================================
# LEGACY CLI COMPATIBILITY
# ==========================================================

def legacy_main(argv=None):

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

    parser.add_argument(

        "--similarity-threshold",

        type=float,

        default=0.85

    )

    args = parser.parse_args(argv)

    if not 0 < args.similarity_threshold <= 1:

        parser.error(
            "--similarity-threshold must be in (0, 1]"
        )

    if args.days < 0:

        parser.error(
            "--days cannot be negative"
        )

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

    add_period_metadata(

        result,

        rows,

        rows,

        reference,

        args.days,

        args.similarity_threshold

    )

    prepare_public_export(result)

    save_export(result, args.output)

    print(
        f"Collected posts: {result['total_posts']}"
    )

    print(
        f"Analyzed posts: {result['analyzed_posts']}"
    )

    print(
        f"Signals: {result['coordination_signal_groups']}"
    )

    print(f"Output: {args.output}")

    return result


# ==========================================================
# SELF TESTS
# ==========================================================

def run_self_tests():

    from tempfile import TemporaryDirectory

    # URL validation

    assert canonical_url(
        "https://www"
    ) is None

    assert canonical_url(

        "https://www.example.com/news?utm_source=x"

    ) == "https://example.com/news"

    assert canonical_url(
        "https://t.co/a"
    ) is None

    assert extract_embedded_urls(

        "https://www https://example.com/a"

    )[1:] == (2, 1)

    # Existing V11 analysis tests

    reference = datetime(

        2026,

        12,

        10,

        tzinfo=timezone.utc

    )

    rows = [

        dict(

            source="reddit",

            author=author,

            text=(

                "Migration policy and border security "

                f"research example number {day}."

            ),

            published_at=(

                reference

                - timedelta(days=day)

                + timedelta(seconds=i)

            ).isoformat(),

            source_post_id=f"{day}-{author}",

            url=f"https://example.com/{day}/{author}"

        )

        for day in (2, 4)

        for i, author in enumerate(("a", "b"))

    ]

    result = analyze_v11(

        rows,

        reference

    )

    assert result["extended_network"]["edge_count"] == 1

    assert result["narrative_analysis"]["categorized_posts"] == 4

    assert (

        result["historical_analysis"]

        ["periods_days"]

        ["7"]

        ["current_signals"]

        == 2

    )

    assert not (

        result["historical_analysis"]

        ["periods_days"]

        ["90"]

        ["comparison_available"]

    )

    assert (

        result["behavior_analysis"]

        ["platforms"]

        ["reddit"]

        ["observed_authors"]

        == 2

    )

    assert extended_network([])["edge_count"] == 0

    # Full history database test

    with TemporaryDirectory() as directory:

        test_db = Path(directory) / "test.db"

        connection = sqlite3.connect(test_db)

        try:

            connection.execute(

                """

                CREATE TABLE collected_posts (

                    source TEXT,

                    source_post_id TEXT,

                    author TEXT,

                    text TEXT,

                    published_at TEXT,

                    url TEXT

                )

                """

            )

            test_dates = [

                reference - timedelta(days=365),

                reference - timedelta(days=180),

                reference - timedelta(days=30),

                reference

            ]

            for i, timestamp in enumerate(test_dates):

                connection.execute(

                    """

                    INSERT INTO collected_posts

                    VALUES (?, ?, ?, ?, ?, ?)

                    """,

                    (

                        "reddit",

                        str(i),

                        f"test_author_{i}",

                        "Migration policy test content "
                        "for full history validation.",

                        timestamp.isoformat(),

                        None

                    )

                )

            connection.commit()

        finally:

            connection.close()

        full_rows, full_reference = load_posts(

            test_db,

            0

        )

        recent_rows, _ = load_posts(

            test_db,

            90,

            as_of=full_reference

        )

        bounded, bounded_ref = load_posts(test_db, 0, as_of=reference,
                                         start_date="2026-06-13")
        assert len(bounded) == 3
        assert min(row["_date"] for row in bounded).date().isoformat() == "2026-06-13"
        bounded_recent, _ = load_posts(test_db, 90, as_of=reference,
                                      start_date="2026-12-01")
        assert len(bounded_recent) == 1
        bounded_result = analyze_v11(bounded, bounded_ref)
        add_period_metadata(bounded_result, bounded, bounded, bounded_ref,
                            0, 0.85, start_date="2026-06-13")
        assert bounded_result["analysis_period"]["mode"] == "since_start_date"
        assert bounded_result["analysis_period"]["configured_start_date"] == "2026-06-13"
        assert len(full_rows) == 4

        assert len(recent_rows) == 2

        assert full_reference == reference

        test_result = analyze_v11(

            full_rows,

            full_reference,

            history_rows=full_rows

        )

        add_period_metadata(

            test_result,

            full_rows,

            full_rows,

            full_reference,

            0,

            0.85

        )

        assert (

            test_result["analysis_period"]["mode"]

            == "full_history"

        )

        assert (

            test_result["analysis_period"]["observed_days"]

            == 366

        )

        assert (

            test_result["parameters"]["days"]

            == 0

        )

        test_output = Path(directory) / "test.json"

        prepare_public_export(test_result)

        save_export(test_result, test_output)

        assert test_output.is_file()

        loaded = json.loads(

            test_output.read_text(
                encoding="utf-8"
            )

        )

        assert loaded["analysis_period"]["selected_posts"] == 4

    # Public export test

    prepare_public_export(result)

    for signal in result.get("signals", []):

        assert "evidence" not in signal

        assert "text_hash" not in signal

    print("V11 self-tests passed")

    print("V12 full history self-tests passed")

    print("Public export self-tests passed")


# ==========================================================
# MAIN
# ==========================================================

def main(argv=None):

    parser = argparse.ArgumentParser(

        description=(

            "Bot coordination V11.0 - "

            "V12 dashboard full history support"

        )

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

        default=0,

        help=(

            "Analysis period in days. "

            "0 = complete available history."

        )

    )

    parser.add_argument(

        "--window-minutes",

        type=int,

        default=120

    )

    parser.add_argument(

        "--min-authors",

        type=int,

        default=2

    )

    parser.add_argument(

        "--similarity-threshold",

        type=float,

        default=0.85

    )

    parser.add_argument(

        "--self-test",

        action="store_true"

    )

    parser.add_argument("--start-date", default=None,
                        help="Inclusive UTC publication date (YYYY-MM-DD)")

    args = parser.parse_args(argv)
    if args.start_date is not None:
        try:
            parsed = datetime.strptime(args.start_date, "%Y-%m-%d")
            if parsed.date().isoformat() != args.start_date:
                raise ValueError("Noncanonical date")
        except ValueError:
            parser.error("--start-date must be YYYY-MM-DD")

    if (

        args.days < 0

        or args.window_minutes < 1

        or args.min_authors < 2

        or not 0 < args.similarity_threshold <= 1

    ):

        parser.error(
            "Invalid analysis parameters"
        )

    # Run built-in validation tests.

    run_self_tests()

    if args.self_test:

        return

    # Load requested analysis period.

    rows, reference = load_posts(

        args.db,

        args.days,
        start_date=args.start_date

    )

    if not rows:

        raise SystemExit(

            "ERROR: No dated posts available for analysis."

        )

    # Avoid reading the same database twice
    # when complete history is selected.

    if args.days == 0:

        history = rows

    else:

        history, _ = load_posts(

            args.db,

            max(180, args.days),

            as_of=reference, start_date=args.start_date

        )

    print("=" * 65)

    print("MIGRATION OSINT MONITOR")

    print("BOT AND COORDINATION ANALYSIS")

    print("=" * 65)

    print(

        "Analysis version:",

        ANALYSIS_VERSION

    )

    print(

        "Analysis mode:",

        "SINCE_START_DATE" if args.start_date and args.days == 0 else
        "FULL_HISTORY"

        if args.days == 0

        else "FIXED_PERIOD"

    )

    print(

        "Requested days:",

        "ALL"

        if args.days == 0

        else args.days

    )

    print(

        "Reference time:",

        reference.isoformat()

    )

    print(

        "Selected posts:",

        len(rows)

    )

    print(

        "Historical posts:",

        len(history)

    )

    print(

        "Coordination window:",

        args.window_minutes

    )

    print(

        "Minimum authors:",

        args.min_authors

    )

    print(

        "Similarity threshold:",

        args.similarity_threshold

    )

    # Execute existing V11 analysis modules.

    result = analyze_v11(

        rows,

        reference,

        args.window_minutes,

        args.min_authors,

        args.similarity_threshold,

        history

    )

    # Add V12 full history metadata.

    add_period_metadata(

        result,

        rows,

        history,

        reference,

        args.days,

        args.similarity_threshold,
        start_date=args.start_date

    )

    # Remove direct post references
    # before saving public dashboard JSON.

    prepare_public_export(result)

    # Save output atomically.

    save_export(

        result,

        args.output

    )

    period = result["analysis_period"]

    print("=" * 65)

    print("ANALYSIS PERIOD")

    print("=" * 65)

    print(

        "Earliest observed post:",

        period["start_at"]

    )

    print(

        "Latest observed post:",

        period["end_at"]

    )

    print(

        "Observed calendar days:",

        period["observed_days"]

    )

    print("=" * 65)

    print("ANALYSIS RESULTS")

    print("=" * 65)

    for key in (

        "analyzed_posts",

        "coordination_signal_groups",

        "extended_network",

        "behavior_analysis",

        "narrative_analysis",

        "historical_analysis"

    ):

        value = result[key]

        if isinstance(value, dict):

            summary = {

                k: v

                for k, v in value.items()

                if k not in (

                    "top_patterns",

                    "daily_topics",

                    "daily_text_pair_observations",

                    "hourly_activity_utc"

                )

            }

        else:

            summary = value

        print(key, summary)

    print("=" * 65)

    print("Analysis completed successfully.")

    print("Output:", args.output)

    print("=" * 65)

    return result


if __name__ == "__main__":

    main()
