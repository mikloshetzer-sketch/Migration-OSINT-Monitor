
"""
Migration OSINT Monitor
Bot & Coordination Analysis V7.1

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
from statistics import median
from urllib.parse import (
    urlsplit,
    urlunsplit,
    parse_qsl,
    urlencode,
)


# ==========================================================
# PATHS AND SETTINGS
# ==========================================================

ROOT = Path(__file__).resolve().parents[1]

DEFAULT_DB = ROOT / "database" / "migration_osint_monitor.db"
DEFAULT_OUTPUT = ROOT / "bot-coordination.json"

ANALYSIS_VERSION = "7.1"

URL_RE = re.compile(r"https?://\S+", re.I)

EMBEDDED_URL_RE = re.compile(
    r"https?://[^\s<>\"']+",
    re.I
)

SPACE_RE = re.compile(r"\s+")

INVALID_HOSTS = {
    "www",
    "http",
    "https",
    "localhost",
    "none",
    "null",
    "unknown",
}

SHORTENERS = {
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
    "lnkd.in",
}

TRACKING_PARAMETERS = {
    "fbclid",
    "gclid",
    "dclid",
    "msclkid",
    "mc_cid",
    "mc_eid",
    "igshid",
    "yclid",
    "_hsenc",
    "_hsmi",
}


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
# URL VALIDATION AND NORMALIZATION - V7.1
# ==========================================================

def canonical_url(raw):

    try:

        raw = unescape(str(raw or "")).strip()
        raw = raw.rstrip(".,;!?)]}>\"'")

        if not raw:
            return None

        if any(char.isspace() for char in raw):
            return None

        u = urlsplit(raw)

        if u.scheme.lower() not in ("http", "https"):
            return None

        if u.username is not None or u.password is not None:
            return None

        host = (u.hostname or "").lower().rstrip(".")

        if not host:
            return None

        host = host.encode("idna").decode("ascii")

        if host in INVALID_HOSTS:
            return None

        if "." not in host:
            return None

        if len(host) > 253:
            return None

        labels = host.split(".")

        for label in labels:

            if not re.fullmatch(
                r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?",
                label
            ):
                return None

        if not re.fullmatch(
            r"(?:[a-z]{2,63}|xn--[a-z0-9-]{2,59})",
            labels[-1]
        ):
            return None

        # Normalize conventional www prefix.

        if host.startswith("www."):
            host = host[4:]

        if "." not in host:
            return None

        # Reject unresolved short links.

        if host in SHORTENERS:
            return None

        # Remove known tracking parameters.

        query = urlencode(sorted(
            (key, value)
            for key, value in parse_qsl(
                u.query,
                keep_blank_values=True
            )
            if not key.lower().startswith("utm_")
            and key.lower() not in TRACKING_PARAMETERS
        ))

        port = u.port

        default_port = (
            (u.scheme.lower() == "http" and port == 80)
            or
            (u.scheme.lower() == "https" and port == 443)
        )

        netloc = host

        if port is not None and not default_port:
            netloc += f":{port}"

        return urlunsplit((
            "https",
            netloc,
            u.path or "/",
            query,
            ""
        ))

    except (ValueError, UnicodeError, TypeError):
        return None


def extract_embedded_urls(text):

    raw_text = unescape(str(text or ""))

    raw_urls = EMBEDDED_URL_RE.findall(raw_text)

    valid_urls = set()

    rejected = 0

    for raw_url in raw_urls:

        canonical = canonical_url(raw_url)

        if canonical is None:
            rejected += 1
            continue

        valid_urls.add(canonical)

    return valid_urls, len(raw_urls), rejected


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
# V3 - SIMILAR TEXT COORDINATION
# ==========================================================

def similar_text_signals(
    prepared,
    window,
    threshold=0.85
):

    """
    Exact Jaccard similarity of character trigrams.

    Counts post pairs, not events or confirmed bots.
    """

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
            and item["time"] - records[active[0]][0]["time"]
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
            overlaps.update(index.get(gram, ()))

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
                platform.upper()
                for platform in platforms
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

        "platform_pair_counts":
            dict(sorted(counts.items())),

        "daily_pair_counts":
            dict(sorted(daily.items())),

        "limitations": [
            "Pairs are not unique events or bots.",
            "Shared news and quotations may match.",
            "Not semantic or multilingual paraphrase detection.",
            "No author identifiers exported."
        ]
    }


# ==========================================================
# V4-V7 - ADVANCED ANALYSIS
# ==========================================================

def advanced_analysis(
    rows,
    prepared,
    window,
    pair_contents,
    similarity_threshold
):

    """
    Independent indicators.
    No identity attribution or bot probability.
    """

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

    raw_url_count = 0
    rejected_url_count = 0
    own_url_exclusions = 0

    # ======================================================
    # V4 - URL COORDINATION
    # ======================================================

    for row in rows:

        author = author_key(row)

        timestamp = (
            row.get("_date")
            or as_utc(row.get("published_at"))
        )

        if not author or not timestamp:
            continue

        activity[author].append(timestamp)

        own_url = canonical_url(
            str(row.get("url") or "")
        )

        extracted, raw_count, rejected = (
            extract_embedded_urls(row.get("text"))
        )

        raw_url_count += raw_count
        rejected_url_count += rejected

        if own_url and own_url in extracted:

            extracted.remove(own_url)

            own_url_exclusions += 1

        for link in extracted:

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
                and items[end][0] - items[left][0] <= window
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
                author[0]
                for author in first
            }) > 1

            domain = urlsplit(link).hostname

            domains[domain] += 1

            daily[
                items[left][0].date().isoformat()
            ] += 1

            for a, b in combinations(sorted(first), 2):

                edge = edges[a, b]

                edge["urls"].add(link)

                lag = abs(
                    (first[a] - first[b]).total_seconds()
                )

                edge["lags"].append(lag)

                if first[a] != first[b]:

                    leader = (
                        a if first[a] < first[b] else b
                    )

                    edge["first"][leader] += 1

            left = end

    # ======================================================
    # EXACT TEXT NETWORK
    # ======================================================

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

                pair = tuple(sorted((
                    a["author"],
                    b["author"]
                )))

                if pair[0] == pair[1]:
                    continue

                if content_hash not in pair_contents.get(
                    pair, ()
                ):
                    continue

                edge = edges[pair]

                edge["lags"].append(lag)

                if lag:
                    edge["first"][a["author"]] += 1

    # ======================================================
    # V6 - PRIORITY SCORING
    # ======================================================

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

            "platforms":
                sorted({a[0], b[0]}),

            "distinct_exact_texts": n,

            "distinct_shared_urls": m,

            "median_lag_seconds": lag,

            "timing_observations":
                len(edge["lags"]),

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

    # ======================================================
    # V7 - NETWORK COMPONENTS
    # ======================================================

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

            for next_node in graph[current] - seen:

                seen.add(next_node)

                stack.append(next_node)

        sizes.append(size)

    # ======================================================
    # V5 - TEMPORAL ACTIVITY
    # ======================================================

    frequencies = defaultdict(list)

    for author, times in activity.items():

        frequencies[author[0]].append(
            len(times)
        )

    # ======================================================
    # ADVANCED RESULTS
    # ======================================================

    return {

        "url_coordination": {

            "distinct_embedded_urls":
                len(links),

            "shared_url_windows":
                url_events,

            "cross_platform_windows":
                cross,

            "top_domains":
                dict(domains.most_common(30)),

            "daily_windows":
                dict(sorted(daily.items())),

            "url_validation": {

                "version": "7.1",

                "raw_url_occurrences":
                    raw_url_count,

                "accepted_url_occurrences":
                    raw_url_count - rejected_url_count,

                "rejected_url_occurrences":
                    rejected_url_count,

                "own_url_exclusions":
                    own_url_exclusions,

                "rejection_rate_percent": (
                    round(
                        100 * rejected_url_count
                        / raw_url_count,
                        2
                    )
                    if raw_url_count
                    else 0.0
                ),

                "scope": (
                    "Posts with valid author and timestamp."
                ),

                "domain_validation": True,

                "html_entity_decoding": True,

                "tracking_parameter_removal": True,

                "shortener_exclusion": True,

                "www_prefix_normalization": True
            },

            "method": (
                "Embedded HTTP URLs only; "
                "syntactic domain validation; "
                "HTML entities decoded; "
                "tracking parameters removed; "
                "unresolved short links excluded; "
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

            "edge_count":
                len(patterns),

            "node_count":
                len(graph),

            "component_count":
                len(sizes),

            "component_sizes":
                sorted(sizes, reverse=True),

            "top_patterns":
                patterns[:100],

            "score_method": (
                "10 per distinct exact text and URL, "
                "capped at 40 each; "
                "10 for both types; "
                "10 for median lag <=300 seconds. "
                "Heuristic, not calibrated; "
                "correlated indicators possible. "
                "Similar-text matches remain separate."
            ),

            "limitations": [

                "Shared news sources may produce matches.",

                "Timing observations can repeat across "
                "text and URL indicators.",

                "No author identifiers or graph adjacency "
                "exported.",

                "URL extraction limited to stored text; "
                "no redirect resolution.",

                "Domain validation is syntactic, "
                "not DNS or HTTP verification.",

                "WWW and scheme normalization are "
                "heuristic equivalence rules."
            ]
        }
    }


# ==========================================================
# V1-V2 - EXACT AND RECURRING COORDINATION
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

    # Group identical normalized texts.

    groups = defaultdict(list)

    for item in prepared:

        groups[item["hash"]].append(item)

    events = []

    pair_contents = defaultdict(set)

    pair_events = Counter()

    window = timedelta(
        minutes=window_minutes
    )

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
                and items[end]["time"] - start["time"]
                <= window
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
                sorted(authors), 2
            ):

                pair_contents[pair].add(key)

                pair_events[pair] += 1

            events.append({

                "indicator":
                    "IDENTICAL_TEXT_MULTI_AUTHOR_WINDOW",

                "text_hash":
                    key[:20],

                "start_at":
                    candidates[0]["time"].isoformat(),

                "end_at":
                    candidates[-1]["time"].isoformat(),

                "post_count":
                    len(candidates),

                "distinct_authors":
                    len(authors),

                "platforms":
                    platforms,

                "cross_platform":
                    len(platforms) > 1,

                "evidence": [

                    {

                        "source":
                            item["row"].get("source"),

                        "url":
                            item["row"].get("url"),

                        "published_at":
                            item["time"].isoformat()
                    }

                    for item
                    in candidates[:sample_limit]
                ]
            })

            # Prevent overlapping windows from
            # inflating the number of detected signals.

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

    # ======================================================
    # V2 - RECURRING AUTHOR PAIRS
    # ======================================================

    recurring = []

    for pair, hashes in pair_contents.items():

        if len(hashes) < 2:
            continue

        recurring.append({

            "platforms":
                sorted({a[0] for a in pair}),

            "distinct_contents":
                len(hashes),

            "shared_events":
                pair_events[pair],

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

    # ======================================================
    # FINAL ANALYSIS RESULTS
    # ======================================================

    return {

        "schema_version": "1.0",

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

            "pair_count":
                len(recurring),

            "cross_platform_pair_count":
                sum(
                    x["cross_platform"]
                    for x in recurring
                ),

            "pair_distribution":
                dict(sorted(
                    Counter(
                        x["distinct_contents"]
                        for x in recurring
                    ).items()
                )),

            "top_pair_patterns":
                recurring[:100],

            "exported_pair_patterns":
                min(len(recurring), 100),

            "method": (
                "Distinct normalized texts shared "
                "in detected windows by the same "
                "platform-scoped author pair; "
                "identifiers omitted."
            )
        },

        "generated_at":
            datetime.now(timezone.utc).isoformat(),

        "reference_at":
            reference.isoformat()
            if reference
            else None,

        "status":
            "SIGNALS_ONLY_NOT_BOT_PROOF",

        "method": (
            "Identical normalized text among "
            f"at least {min_authors} distinct authors "
            f"within a {window_minutes}-minute window."
        ),

        "parameters": {

            "window_minutes":
                window_minutes,

            "min_chars":
                min_chars,

            "min_authors":
                min_authors
        },

        "total_posts":
            len(rows),

        "analyzed_posts":
            len(prepared),

        "excluded_posts":
            dict(excluded),

        "distinct_authors":
            len({
                item["author"]
                for item in prepared
            }),

        "coordination_signal_groups":
            len(events),

        "cross_platform_signals":
            sum(
                event["cross_platform"]
                for event in events
            ),

        "platform_counts":
            dict(sorted(platform_counts.items())),

        "analyzed_platform_counts":
            dict(sorted(
                analyzed_platform_counts.items()
            )),

        "signal_platform_counts":
            dict(sorted(
                signal_platform_counts.items()
            )),

        "daily_signals": [

            {
                "date": date,
                "count": count
            }

            for date, count
            in sorted(daily_signals.items())
        ],

        "limitations": [

            "Identical content can result from legitimate "
            "news syndication, quotation or advocacy.",

            "No profile-level bot probability or attribution.",

            "No cross-platform identity matching.",

            "Posts without author, timestamp or sufficient "
            "text are excluded from text analysis.",

            "The analysis covers collected posts only, "
            "not the entire platform.",

            "Telegram channel names may represent "
            "publishers rather than individual users.",

            "Similar-text pairs and exact-text groups "
            "are different measurement units.",

            "URL validation does not reconstruct "
            "previously truncated links."
        ],

        "signals":
            events[:100]
    }


# ==========================================================
# V7.1 - URL SELF-TESTS
# ==========================================================

def run_url_self_tests():

    cases = [

        ("https://www", None),

        ("https://localhost", None),

        ("https://www.", None),

        ("https://t.co/abc123", None),

        ("https://bit.ly/abc123", None),

        ("https://www.bit.ly/abc123", None),

        ("https://example..com/news", None),

        ("https://-example.com/news", None),

        ("https://user:pass@example.com/news", None),

        ("https://example.com:99999/news", None),

        (
            "https://example.com/news",
            "https://example.com/news"
        ),

        (
            "https://www.example.com/news",
            "https://example.com/news"
        ),

        (
            "https://example.com/news?utm_source=x",
            "https://example.com/news"
        ),

        (
            "https://example.com/news?id=123&fbclid=test",
            "https://example.com/news?id=123"
        ),

        (
            "https://example.com/news?id=123&amp;utm_source=x",
            "https://example.com/news?id=123"
        ),

        (
            "https://example.com/news#section",
            "https://example.com/news"
        ),

        (
            "https://example.com/news.",
            "https://example.com/news"
        ),

        (
            "https://example.com:443/news",
            "https://example.com/news"
        )
    ]

    passed = 0

    for raw, expected in cases:

        result = canonical_url(raw)

        if result != expected:

            raise AssertionError(
                f"URL self-test failed: {raw!r}; "
                f"expected {expected!r}; "
                f"received {result!r}"
            )

        passed += 1

    urls, total, rejected = extract_embedded_urls(
        'Read <a href="https://example.com/news'
        '?id=1&amp;utm_source=x">news</a> '
        'and https://www'
    )

    if (
        urls != {"https://example.com/news?id=1"}
        or total != 2
        or rejected != 1
    ):
        raise AssertionError(
            "Embedded URL extraction self-test failed"
        )

    passed += 1

    print(f"URL self-tests passed: {passed}")

    return passed


# ==========================================================
# JSON EXPORT
# ==========================================================

def save_export(result, output_path):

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
        description=(
            "Bot and coordination signal monitor V7.1"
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

    parser.add_argument(
        "--self-test",
        action="store_true",
        help="Run URL validation self-tests and exit."
    )

    args = parser.parse_args(argv)

    if args.self_test:

        run_url_self_tests()

        return

    if not 0 < args.similarity_threshold <= 1:

        parser.error(
            "--similarity-threshold must be in (0, 1]"
        )

    if args.days < 1:

        parser.error(
            "--days must be positive"
        )

    # Run URL validation tests before database analysis.

    run_url_self_tests()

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

    save_export(
        result,
        args.output
    )

    url_result = result["url_coordination"]

    validation = url_result["url_validation"]

    network = result["priority_network"]

    print("=" * 60)
    print("MIGRATION OSINT - BOT COORDINATION ANALYSIS V7.1")
    print("=" * 60)

    print(
        f"Collected posts: "
        f"{result['total_posts']:,}"
    )

    print(
        f"Analyzed posts: "
        f"{result['analyzed_posts']:,}"
    )

    print(
        f"Distinct authors: "
        f"{result['distinct_authors']:,}"
    )

    print(
        f"Signals: "
        f"{result['coordination_signal_groups']:,}"
    )

    print(
        f"Cross-platform: "
        f"{result['cross_platform_signals']:,}"
    )

    print(
        f"Recurring pairs: "
        f"{result['recurring_coordination']['pair_count']:,}"
    )

    print(
        f"Similar text pairs: "
        f"{result['similar_text_coordination']['matching_post_pairs']:,}"
    )

    print("-" * 60)
    print("URL VALIDATION V7.1")
    print("-" * 60)

    print(
        f"Raw URL occurrences: "
        f"{validation['raw_url_occurrences']:,}"
    )

    print(
        f"Accepted URL occurrences: "
        f"{validation['accepted_url_occurrences']:,}"
    )

    print(
        f"Rejected URL occurrences: "
        f"{validation['rejected_url_occurrences']:,}"
    )

    print(
        f"Rejection rate: "
        f"{validation['rejection_rate_percent']:.2f}%"
    )

    print(
        f"Distinct valid URLs: "
        f"{url_result['distinct_embedded_urls']:,}"
    )

    print(
        f"Shared URL windows: "
        f"{url_result['shared_url_windows']:,}"
    )

    print(
        f"Cross-platform URL windows: "
        f"{url_result['cross_platform_windows']:,}"
    )

    print("Top valid domains:")

    for domain, count in list(
        url_result["top_domains"].items()
    )[:10]:

        print(f"  {domain}: {count}")

    print("-" * 60)
    print("NETWORK ANALYSIS")
    print("-" * 60)

    print(
        f"Edges: {network['edge_count']:,}"
    )

    print(
        f"Nodes: {network['node_count']:,}"
    )

    print(
        f"Components: {network['component_count']:,}"
    )

    print(
        f"Largest component: "
        f"{max(network['component_sizes'], default=0)}"
    )

    print("=" * 60)

    print(f"Output: {args.output}")

    return result


if __name__ == "__main__":
    main()

