
"""
Migration OSINT Monitor
Bot and Coordination Analysis V11.0

V8: Extended coordination network
V9: Temporal behavior analysis
V10: Migration topic analysis
V11: Historical comparison

Coordination indicators are not proof of bot activity.
"""

from collections import Counter, defaultdict, deque
from datetime import datetime, timedelta, timezone
from itertools import combinations
from statistics import median, pstdev
from pathlib import Path
import argparse
import hashlib
import re

from analysis import bot_coordination as base


VERSION = "11.0"

ROOT = Path(__file__).resolve().parents[1]

DEFAULT_DB = ROOT / "database" / "migration_osint_monitor.db"
DEFAULT_OUTPUT = ROOT / "bot-coordination.json"


TOPICS = {
    "migration_routes": [
        "migration route", "migrant route",
        "ruta migratoria", "route migratoire",
        "migrációs útvonal", "canary islands",
        "canarias", "ceuta", "melilla",
        "lampedusa", "mediterranean",
        "طريق الهجرة"
    ],
    "border_security": [
        "border security", "border crossing",
        "border control", "frontera",
        "contrôle aux frontières",
        "határvédelem", "határátlépés",
        "مراقبة الحدود"
    ],
    "human_smuggling": [
        "human smuggling", "migrant smuggling",
        "people smugglers", "passeurs",
        "trafico de migrantes",
        "tráfico de migrantes",
        "embercsempészet", "تهريب المهاجرين"
    ],
    "migration_policy": [
        "migration policy", "immigration policy",
        "asylum policy", "deportation",
        "politique migratoire",
        "política migratoria",
        "migrációs politika", "kitoloncolás",
        "سياسة الهجرة"
    ],
    "humanitarian_situation": [
        "humanitarian crisis", "rescue operation",
        "refugee camp", "missing migrants",
        "crisis humanitaria",
        "crise humanitaire",
        "humanitárius válság",
        "أزمة إنسانية"
    ],
    "security_related": [
        "security threat", "terrorism",
        "organized crime", "violent incident",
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
        "fake news", "disinformation",
        "misinformation", "fact check",
        "désinformation", "desinformación",
        "dezinformáció", "álhír"
    ]
}


def prepare_posts(rows, min_chars=45):

    prepared = []

    for row in rows:

        author = base.author_key(row)

        timestamp = (
            row.get("_date")
            or base.as_utc(row.get("published_at"))
        )

        text = base.normalize(row.get("text"))

        if not author or not timestamp:
            continue

        if len(text) < min_chars:
            continue

        prepared.append({
            "author": author,
            "time": timestamp,
            "text": text,
            "row": row,
            "hash": hashlib.sha256(
                text.encode("utf-8")
            ).hexdigest()
        })

    return sorted(
        prepared,
        key=lambda item: item["time"]
    )


def topic_labels(text):

    text = base.normalize(text)

    labels = []

    for topic, keywords in TOPICS.items():

        for keyword in keywords:

            phrase = base.normalize(keyword)

            pattern = (
                r"(?<!\w)"
                + re.escape(phrase)
                + r"(?!\w)"
            )

            if re.search(pattern, text):

                labels.append(topic)
                break

    return labels


# ==========================================================
# V8 - EXTENDED COORDINATION NETWORK
# ==========================================================

def extended_network(
    prepared,
    window_minutes=120,
    similarity_threshold=0.85
):

    window = timedelta(minutes=window_minutes)

    active = deque()
    records = {}
    index = defaultdict(set)

    edges = defaultdict(
        lambda: {
            "exact": set(),
            "similar": set(),
            "urls": set(),
            "lags": [],
            "dates": set()
        }
    )

    daily = Counter()

    for i, item in enumerate(prepared):

        while active:

            old = active[0]

            if (
                item["time"] - records[old][0]["time"]
                <= window
            ):
                break

            active.popleft()

            _, old_grams = records.pop(old)

            for gram in old_grams:

                index[gram].discard(old)

                if not index[gram]:
                    del index[gram]

        text = item["text"]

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

            if item["author"] == other["author"]:
                continue

            exact = item["hash"] == other["hash"]

            similarity = overlap / (
                len(grams)
                + len(other_grams)
                - overlap
            )

            if not exact and similarity < similarity_threshold:
                continue

            pair = tuple(sorted((
                item["author"],
                other["author"]
            )))

            edge = edges[pair]

            if exact:

                edge["exact"].add(item["hash"])

            else:

                content_pair = tuple(sorted((
                    item["hash"],
                    other["hash"]
                )))

                edge["similar"].add(content_pair)

            lag = abs(
                (
                    item["time"] - other["time"]
                ).total_seconds()
            )

            edge["lags"].append(lag)

            day = item["time"].date().isoformat()

            edge["dates"].add(day)

            daily[day] += 1

        records[i] = (item, grams)

        active.append(i)

        for gram in grams:
            index[gram].add(i)

    # Shared URL evidence

    links = defaultdict(list)

    for item in prepared:

        urls, _, _ = base.extract_embedded_urls(
            item["row"].get("text")
        )

        own_url = base.canonical_url(
            item["row"].get("url")
        )

        urls.discard(own_url)

        for url in urls:

            links[url].append((
                item["time"],
                item["author"]
            ))

    for url, items in links.items():

        items.sort()

        for i, (time_a, author_a) in enumerate(items):

            for time_b, author_b in items[i + 1:]:

                if time_b - time_a > window:
                    break

                if author_a == author_b:
                    continue

                pair = tuple(sorted((
                    author_a,
                    author_b
                )))

                edges[pair]["urls"].add(url)

                edges[pair]["dates"].add(
                    time_b.date().isoformat()
                )

    graph = defaultdict(set)

    patterns = []

    platform_edges = Counter()

    for (a, b), edge in edges.items():

        exact = len(edge["exact"])
        similar = len(edge["similar"])
        urls = len(edge["urls"])

        # Require repeated observations on different days.
        # This reduces single-event amplification.

        if len(edge["dates"]) < 2:
            continue

        if max(exact, similar, urls) < 2:
            continue

        graph[a].add(b)
        graph[b].add(a)

        platforms = sorted({a[0], b[0]})

        for platform in platforms:
            platform_edges[platform] += 1

        patterns.append({
            "platforms": platforms,
            "exact_texts": exact,
            "similar_text_pairs": similar,
            "shared_urls": urls,
            "active_days": len(edge["dates"]),
            "median_lag_seconds": (
                median(edge["lags"])
                if edge["lags"]
                else None
            ),
            "cross_platform": a[0] != b[0]
        })

    visited = set()

    component_sizes = []

    for node in graph:

        if node in visited:
            continue

        stack = [node]

        visited.add(node)

        size = 0

        while stack:

            current = stack.pop()

            size += 1

            for neighbor in graph[current] - visited:

                visited.add(neighbor)
                stack.append(neighbor)

        component_sizes.append(size)

    patterns.sort(
        key=lambda x: (
            -x["active_days"],
            -x["exact_texts"],
            -x["similar_text_pairs"],
            -x["shared_urls"]
        )
    )

    return {
        "candidate_author_pairs": len(edges),
        "edge_count": len(patterns),
        "node_count": len(graph),
        "component_count": len(component_sizes),
        "component_sizes": sorted(
            component_sizes,
            reverse=True
        ),
        "largest_component": max(
            component_sizes,
            default=0
        ),
        "cross_platform_edges": sum(
            p["cross_platform"]
            for p in patterns
        ),
        "platform_edges": dict(platform_edges),
        "daily_text_pair_observations": dict(
            sorted(daily.items())
        ),
        "top_patterns": patterns[:100],
        "minimum_active_days": 2,
        "method": (
            "Repeated exact, similar-text or URL "
            "co-publication across distinct days."
        ),
        "limitations": [
            "Evidence types may overlap.",
            "Similar-text pairs are not independent narratives.",
            "No author identifiers exported.",
            "Network links do not establish collaboration."
        ]
    }


# ==========================================================
# V9 - TEMPORAL BEHAVIOR
# ==========================================================

def behavior_analysis(rows):

    activity = defaultdict(list)

    hourly = defaultdict(Counter)

    for row in rows:

        author = base.author_key(row)

        timestamp = (
            row.get("_date")
            or base.as_utc(row.get("published_at"))
        )

        if not author or not timestamp:
            continue

        activity[author].append(timestamp)

        hourly[author[0]][timestamp.hour] += 1

    results = defaultdict(
        lambda: {
            "observed_authors": 0,
            "eligible_authors": 0,
            "regular_interval_patterns": 0,
            "high_volume_patterns": 0,
            "burst_patterns": 0
        }
    )

    for author, times in activity.items():

        platform = author[0]

        stats = results[platform]

        stats["observed_authors"] += 1

        times.sort()

        if len(times) < 10:
            continue

        stats["eligible_authors"] += 1

        intervals = [
            (b - a).total_seconds()
            for a, b in zip(times, times[1:])
        ]

        positive_intervals = [
            value for value in intervals
            if value > 0
        ]

        if len(positive_intervals) >= 9:

            mean_interval = (
                sum(positive_intervals)
                / len(positive_intervals)
            )

            cv = (
                pstdev(positive_intervals)
                / mean_interval
            )

            if cv <= 0.15:

                stats["regular_interval_patterns"] += 1

        daily_counts = Counter(
            t.date().isoformat()
            for t in times
        )

        if max(daily_counts.values()) >= 30:

            stats["high_volume_patterns"] += 1

        left = 0

        max_burst = 0

        for right, timestamp in enumerate(times):

            while (
                timestamp - times[left]
                > timedelta(minutes=10)
            ):

                left += 1

            max_burst = max(
                max_burst,
                right - left + 1
            )

        if max_burst >= 10:

            stats["burst_patterns"] += 1

    return {
        "platforms": dict(results),
        "hourly_activity_utc": {
            platform: {
                str(hour): counts.get(hour, 0)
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
            "Collected sample activity only.",
            "Thresholds are exploratory, not calibrated.",
            "Scheduled legitimate publishers may match.",
            "Telegram channels are not individual users.",
            "Behavior indicators may overlap."
        ]
    }


# ==========================================================
# V10 - MIGRATION TOPIC ANALYSIS
# ==========================================================

def narrative_analysis(prepared):

    topic_counts = Counter()

    platforms = defaultdict(Counter)

    daily = defaultdict(Counter)

    uncategorized = 0

    for item in prepared:

        labels = topic_labels(item["text"])

        if not labels:

            uncategorized += 1
            continue

        platform = item["author"][0]

        date = item["time"].date().isoformat()

        for topic in labels:

            topic_counts[topic] += 1

            platforms[platform][topic] += 1

            daily[date][topic] += 1

    return {
        "analyzed_posts": len(prepared),
        "categorized_posts": (
            len(prepared) - uncategorized
        ),
        "uncategorized_posts": uncategorized,
        "topic_counts": dict(
            topic_counts.most_common()
        ),
        "platform_topics": {
            platform: dict(counts)
            for platform, counts in platforms.items()
        },
        "daily_topics": {
            date: dict(counts)
            for date, counts in sorted(daily.items())
        },
        "method": (
            "Multilingual keyword-based "
            "multi-label topic classification."
        ),
        "limitations": [
            "Topic categories are not verified narratives.",
            "Keyword mentions do not establish endorsement.",
            "Verification-related terms do not prove falsehood.",
            "Posts may belong to multiple categories.",
            "Language coverage is incomplete."
        ]
    }


# ==========================================================
# V11 - HISTORICAL ANALYSIS
# ==========================================================

def historical_analysis(
    prepared,
    reference,
    window_minutes=120
):

    groups = defaultdict(list)

    for item in prepared:

        groups[item["hash"]].append(item)

    events = []

    window = timedelta(minutes=window_minutes)

    for content_hash, items in groups.items():

        items.sort(key=lambda x: x["time"])

        left = 0

        while left < len(items):

            end = left + 1

            while (
                end < len(items)
                and items[end]["time"] - items[left]["time"]
                <= window
            ):

                end += 1

            candidates = items[left:end]

            authors = {
                item["author"]
                for item in candidates
            }

            if len(authors) < 2:

                left += 1
                continue

            events.append({
                "time": candidates[-1]["time"],
                "hash": content_hash
            })

            left = end

    earliest = min(
        (item["time"] for item in prepared),
        default=None
    )

    periods = {}

    for days in (1, 7, 30, 90):

        duration = timedelta(days=days)

        current_start = reference - duration

        previous_start = current_start - duration

        current_posts = sum(
            current_start < item["time"] <= reference
            for item in prepared
        )

        previous_posts = sum(
            previous_start < item["time"] <= current_start
            for item in prepared
        )

        current_events = [
            event for event in events
            if current_start < event["time"] <= reference
        ]

        previous_events = [
            event for event in events
            if previous_start < event["time"] <= current_start
        ]

        current_patterns = Counter(
            event["hash"]
            for event in current_events
        )

        previous_patterns = Counter(
            event["hash"]
            for event in previous_events
        )

        common = (
            current_patterns.keys()
            & previous_patterns.keys()
        )

        current_rate = (
            1000 * len(current_events) / current_posts
            if current_posts else None
        )

        previous_rate = (
            1000 * len(previous_events) / previous_posts
            if previous_posts else None
        )

        coverage = bool(
            earliest
            and earliest <= previous_start
        )

        comparable = (
            coverage
            and current_posts > 0
            and previous_posts > 0
        )

        periods[str(days)] = {
            "current_posts": current_posts,
            "previous_posts": previous_posts,
            "current_signals": len(current_events),
            "previous_signals": len(previous_events),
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
            "comparison_available": comparable,
            "new_in_current_period": (
                len(
                    current_patterns.keys()
                    - previous_patterns.keys()
                )
                if comparable else None
            ),
            "recurring_patterns": (
                len(common)
                if comparable else None
            ),
            "strengthening_patterns": (
                sum(
                    current_patterns[key] / current_posts
                    > previous_patterns[key] / previous_posts
                    for key in common
                )
                if comparable else None
            ),
            "weakening_patterns": (
                sum(
                    current_patterns[key] / current_posts
                    < previous_patterns[key] / previous_posts
                    for key in common
                )
                if comparable else None
            ),
            "rate_change_percent": (
                round(
                    100 * (
                        current_rate - previous_rate
                    ) / previous_rate,
                    2
                )
                if comparable and previous_rate
                else None
            )
        }

    return {
        "reference_at": reference.isoformat(),
        "earliest_observed_post": (
            earliest.isoformat()
            if earliest else None
        ),
        "periods_days": periods,
        "method": (
            "Equal-length historical periods; "
            "exact-text coordination windows; "
            "rates normalized by analyzed post volume."
        ),
        "limitations": [
            "Historical patterns are content patterns.",
            "New means absent from the previous period.",
            "Incomplete comparison periods are flagged.",
            "Observed date span does not guarantee continuous collection.",
            "Collection changes may affect observed rates."
        ]
    }


# ==========================================================
# COMBINED ANALYSIS
# ==========================================================

def analyze_v11(
    rows,
    reference,
    window_minutes=120,
    min_authors=2,
    similarity_threshold=0.85,
    history_rows=None
):

    result = base.analyze(
        rows,
        window_minutes=window_minutes,
        min_authors=min_authors,
        reference=reference,
        similarity_threshold=similarity_threshold
    )

    prepared = prepare_posts(rows)

    history_prepared = (
        prepare_posts(history_rows)
        if history_rows is not None
        else prepared
    )

    result["analysis_version"] = VERSION

    result["extended_network"] = extended_network(
        prepared,
        window_minutes,
        similarity_threshold
    )

    result["behavior_analysis"] = behavior_analysis(
        rows
    )

    result["narrative_analysis"] = narrative_analysis(
        prepared
    )

    result["historical_analysis"] = historical_analysis(
        history_prepared,
        reference,
        window_minutes
    )

    result["limitations"].extend([
        "V8-V11 indicators are exploratory.",
        "No bot probability or identity attribution.",
        "Topic labels do not establish intent."
    ])

    return result


# ==========================================================
# SELF-TESTS
# ==========================================================

def run_self_tests():

    base.run_url_self_tests()

    reference = datetime(
        2026, 12, 10,
        tzinfo=timezone.utc
    )

    rows = []

    for day in (2, 4):

        for author, seconds in (
            ("test_a", 0),
            ("test_b", 8)
        ):

            rows.append({
                "source": "reddit",
                "author": author,
                "text": (
                    "Migration policy and border security "
                    f"research example number {day}."
                ),
                "published_at": (
                    reference
                    - timedelta(days=day)
                    + timedelta(seconds=seconds)
                ).isoformat(),
                "url": "",
                "source_post_id": (
                    f"{day}-{author}"
                )
            })

    prepared = prepare_posts(rows)

    assert len(prepared) == 4

    network = extended_network(prepared)

    assert network["edge_count"] == 1

    assert network["node_count"] == 2

    assert network["component_count"] == 1

    assert network["largest_component"] == 2

    topics = narrative_analysis(prepared)

    assert topics["categorized_posts"] == 4

    assert topics["topic_counts"]["migration_policy"] == 4

    behavior = behavior_analysis(rows)

    assert behavior["platforms"]["reddit"]["observed_authors"] == 2

    history = historical_analysis(
        prepared,
        reference
    )

    assert history["periods_days"]["7"]["current_signals"] == 2

    assert history["periods_days"]["90"]["comparison_available"] is False

    empty_network = extended_network([])

    assert empty_network["edge_count"] == 0

    print("V11 synthetic self-tests passed.")


# ==========================================================
# MAIN
# ==========================================================

def main(argv=None):

    parser = argparse.ArgumentParser(
        description="Bot Coordination Analysis V11.0"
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
        default=90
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

    args = parser.parse_args(argv)

    if args.days < 1:
        parser.error("--days must be positive")

    if args.window_minutes < 1:
        parser.error("--window-minutes must be positive")

    if args.min_authors < 2:
        parser.error("--min-authors must be at least 2")

    if not 0 < args.similarity_threshold <= 1:
        parser.error("Invalid similarity threshold")

    run_self_tests()

    if args.self_test:
        return

    rows, reference = base.load_posts(
        args.db,
        args.days
    )

    history_rows, _ = base.load_posts(
        args.db,
        max(180, args.days),
        as_of=reference
    )

    result = analyze_v11(
        rows,
        reference,
        window_minutes=args.window_minutes,
        min_authors=args.min_authors,
        similarity_threshold=args.similarity_threshold,
        history_rows=history_rows
    )

    base.save_export(
        result,
        args.output
    )

    print("=" * 60)
    print("BOT AND COORDINATION ANALYSIS V11.0")
    print("=" * 60)

    print(
        "Analyzed posts:",
        result["analyzed_posts"]
    )

    print(
        "Exact coordination signals:",
        result["coordination_signal_groups"]
    )

    print(
        "Similar text pairs:",
        result["similar_text_coordination"]
        ["matching_post_pairs"]
    )

    network = result["extended_network"]

    print("V8 network edges:", network["edge_count"])

    print("V8 network nodes:", network["node_count"])

    print(
        "V8 network components:",
        network["component_count"]
    )

    print(
        "V8 largest component:",
        network["largest_component"]
    )

    print("-" * 60)
    print("V9 BEHAVIOR ANALYSIS")

    for platform, stats in (
        result["behavior_analysis"]["platforms"].items()
    ):

        print(platform, stats)

    print("-" * 60)
    print("V10 MIGRATION TOPICS")

    for topic, count in (
        result["narrative_analysis"]["topic_counts"].items()
    ):

        print(topic, count)

    print("-" * 60)
    print("V11 HISTORICAL ANALYSIS")

    for days, stats in (
        result["historical_analysis"]["periods_days"].items()
    ):

        print(
            f"{days} days:",
            stats["current_signals"],
            "signals"
        )

    print("=" * 60)

    print("Output:", args.output)

    return result


if __name__ == "__main__":
    main()
