
"""V13.3 read-only multilingual regional intelligence."""

import argparse
from collections import Counter, defaultdict
from datetime import datetime, timezone, date
import html
import json
from pathlib import Path
import re
import sqlite3
import unicodedata

from analysis.intelligence_enrichment import IntelligenceEnrichment
from analysis.location_extractor import LocationExtractor


ROOT = Path(__file__).resolve().parent

URL = re.compile(
    r'https?://\S+|www\.\S+',
    re.I
)

PLATFORMS = {
    "x", "reddit", "telegram", "mastodon"
}


def normalize(value):
    value = URL.sub(
        " ",
        html.unescape(value or "")
    )

    value = unicodedata.normalize(
        "NFKC", value
    ).casefold()

    return " ".join(
        re.sub(
            r"[^\w\u0300-\u036f]+",
            " ",
            value
        ).split()
    )


def patterns(words):
    words = sorted(
        {normalize(w) for w in words} - {""},
        key=lambda w: (-len(w), w)
    )

    if not words:
        return re.compile(r"(?!)")

    return re.compile(
        r"(?<!\w)(?:"
        + "|".join(map(re.escape, words))
        + r")(?!\w)"
    )


def timestamp(value):
    try:
        dt = datetime.fromisoformat(
            str(value).replace("Z", "+00:00")
        )

        if dt.tzinfo is None:
            return dt.replace(tzinfo=timezone.utc)

        return dt.astimezone(timezone.utc)

    except (ValueError, TypeError):
        return None


def language_code(value, unknown):
    value = (
        str(value or "")
        .strip()
        .lower()
        .replace("_", "-")
        .split("-")[0]
    )

    if (
        value not in unknown
        and re.fullmatch(r"[a-z]{2,3}", value)
    ):
        return value

    return "unknown"


def matrix(counter):
    out = defaultdict(dict)

    for (a, b), n in sorted(counter.items()):
        out[a][b] = n

    return dict(out)


def percentage(value, total):
    return round(
        100 * value / total, 4
    ) if total else 0.0


def compare_matches(
    counter,
    old_matches,
    new_matches,
    category
):
    old_set = set(old_matches)
    new_set = set(new_matches)

    counter[f"old_{category}_matched"] += int(
        bool(old_set)
    )

    counter[f"new_{category}_matched"] += int(
        bool(new_set)
    )

    counter[f"new_{category}_coverage"] += int(
        not old_set and bool(new_set)
    )

    counter[f"lost_{category}_coverage"] += int(
        bool(old_set) and not new_set
    )

    counter[f"changed_{category}_classification"] += int(
        old_set != new_set
    )

    counter[f"added_{category}_labels"] += len(
        new_set - old_set
    )

    counter[f"removed_{category}_labels"] += len(
        old_set - new_set
    )


def comparison_summary(counter, total):
    result = dict(counter)

    for category in ("region", "topic"):

        old = counter[
            f"old_{category}_matched"
        ]

        new = counter[
            f"new_{category}_matched"
        ]

        result[f"{category}_before_percent"] = (
            percentage(old, total)
        )

        result[f"{category}_after_percent"] = (
            percentage(new, total)
        )

        result[f"{category}_change_pp"] = round(
            percentage(new, total)
            - percentage(old, total),
            4
        )

    result["analyzed_posts"] = total

    return result


def analyze(db, rules, model, start, now=None):

    now = now or datetime.now(timezone.utc)

    config = rules["language_detection"]

    unknown = set(config["unknown_codes"])

    # Original V13.2 rules for comparable baseline.
    old_regions = {
        key: patterns(value["keywords"])
        for key, value in rules["regions"].items()
    }

    old_topics = {
        key: patterns(value["keywords"])
        for key, value in rules["topics"].items()
    }

    enrichment = IntelligenceEnrichment(rules)

    enriched_rules = enrichment.rules

    location_extractor = LocationExtractor()

    counts = defaultdict(Counter)

    cubes = Counter()

    quality = Counter()

    platform_quality = defaultdict(Counter)

    comparison = Counter()

    language_comparison = defaultdict(Counter)

    platform_comparison = defaultdict(Counter)

    location_metadata = {}

    conn = sqlite3.connect(
        Path(db).resolve().as_uri() + "?mode=ro",
        uri=True
    )

    conn.row_factory = sqlite3.Row

    try:

        conn.execute("PRAGMA query_only=ON")

        query = """
            SELECT
                source,
                text,
                language,
                published_at,
                is_noise,
                influence_detected
            FROM collected_posts
        """

        for row in conn.execute(query):

            quality["database_posts"] += 1

            dt = timestamp(row["published_at"])

            if dt is None or dt > now:
                quality["invalid_or_future_date"] += 1
                continue

            if dt.date() < start:
                quality["before_start"] += 1
                continue

            if row["is_noise"]:
                quality["excluded_noise"] += 1
                continue

            raw_text = html.unescape(
                row["text"] or ""
            )

            clean_text = URL.sub(
                " ", raw_text
            )

            text = normalize(raw_text)

            if not text:
                quality["empty_text"] += 1
                continue

            platform = str(
                row["source"]
            ).lower()

            if platform not in PLATFORMS:
                platform = "other"

            day = dt.date().isoformat()

            q = platform_quality[platform]

            quality["analyzed_posts"] += 1

            q["posts"] += 1

            # Language recognition unchanged.
            stored = language_code(
                row["language"], unknown
            )

            detected = "unknown"

            if sum(
                c.isalpha() for c in text
            ) >= config["minimum_characters"]:

                labels, scores = model.predict(
                    text, k=1
                )

                if (
                    len(labels)
                    and float(scores[0])
                    >= config["minimum_confidence"]
                ):
                    detected = language_code(
                        labels[0].removeprefix(
                            "__label__"
                        ),
                        unknown
                    )

            lang = (
                stored
                if stored != "unknown"
                else detected
            )

            origin = (
                "stored"
                if stored != "unknown"
                else (
                    "detected"
                    if detected != "unknown"
                    else "unknown"
                )
            )

            q[origin] += 1

            if (
                stored != "unknown"
                and detected != "unknown"
            ):
                q["comparable_languages"] += 1

                q["language_disagreements"] += int(
                    stored != detected
                )

            # Original classification.
            old_rr = sorted(
                k for k, p in old_regions.items()
                if p.search(text)
            )

            old_tt = sorted(
                k for k, p in old_topics.items()
                if p.search(text)
            )

            # New V13.3 classification.
            classified = enrichment.classify(
                raw_text
            )

            rr = classified["regions"]

            tt = classified["topics"]

            countries = classified["countries"]

            locations = (
                location_extractor.extract_locations(
                    clean_text
                )
            )

            location_ids = set()

            for location in locations:

                location_id = str(
                    location.get("id", "")
                )

                if not location_id:
                    continue

                location_ids.add(location_id)

                location_metadata[location_id] = {
                    "name": location.get("name"),
                    "country": location.get("country"),
                    "latitude": location.get("latitude"),
                    "longitude": location.get("longitude")
                }

            # Compare both rule sets on the same post.
            for target in (
                comparison,
                language_comparison[lang],
                platform_comparison[platform]
            ):

                target["posts"] += 1

                compare_matches(
                    target,
                    old_rr,
                    rr,
                    "region"
                )

                compare_matches(
                    target,
                    old_tt,
                    tt,
                    "topic"
                )

            if rr:
                q["region_matched"] += 1
                quality["region_matched"] += 1

            if tt:
                q["topic_matched"] += 1
                quality["topic_matched"] += 1

            if countries:
                q["country_matched"] += 1
                quality["country_matched"] += 1

            if location_ids:
                q["location_matched"] += 1
                quality["location_matched"] += 1

            if not rr and classified["global_context"]:
                quality["global_context_posts"] += 1

            rr = rr or (
                ["GLOBAL"]
                if classified["global_context"]
                else ["UNKNOWN"]
            )

            tt = tt or ["uncategorized"]

            country_labels = countries or ["UNKNOWN"]

            influence = bool(
                row["influence_detected"]
            )

            # Language distribution.
            counts["language_counts"][lang] += 1

            counts["platform_language"][
                (platform, lang)
            ] += 1

            counts["daily_language"][
                (day, lang)
            ] += 1

            # Regional distribution.
            for region in rr:

                counts["region_counts"][region] += 1

                counts["platform_region"][
                    (platform, region)
                ] += 1

                counts["daily_region"][
                    (day, region)
                ] += 1

                counts["language_region"][
                    (lang, region)
                ] += 1

                if influence:
                    counts["influence_region"][
                        region
                    ] += 1

                for topic in tt:

                    counts["region_topic"][
                        (region, topic)
                    ] += 1

            # Topic distribution.
            for topic in tt:

                counts["topic_counts"][topic] += 1

                counts["language_topic"][
                    (lang, topic)
                ] += 1

                counts["platform_topic"][
                    (platform, topic)
                ] += 1

                counts["daily_topic"][
                    (day, topic)
                ] += 1

                if influence:
                    counts["influence_topic"][
                        topic
                    ] += 1

            # Independent country mentions.
            for country in country_labels:

                counts["country_counts"][
                    country
                ] += 1

                counts["platform_country"][
                    (platform, country)
                ] += 1

                counts["daily_country"][
                    (day, country)
                ] += 1

                counts["language_country"][
                    (lang, country)
                ] += 1

                if influence:
                    counts["influence_country"][
                        country
                    ] += 1

                for topic in tt:

                    counts["country_topic"][
                        (country, topic)
                    ] += 1

                for region in rr:

                    counts["country_region"][
                        (country, region)
                    ] += 1

            # Existing location extractor.
            # Locations are mentions, not event coordinates.
            for location_id in sorted(location_ids):

                counts["location_counts"][
                    location_id
                ] += 1

                counts["platform_location"][
                    (platform, location_id)
                ] += 1

                counts["language_location"][
                    (lang, location_id)
                ] += 1

                counts["daily_location"][
                    (day, location_id)
                ] += 1

                for topic in tt:

                    counts["location_topic"][
                        (location_id, topic)
                    ] += 1

            if influence:

                quality["influence_flagged_posts"] += 1

                counts["influence_language"][
                    lang
                ] += 1

            # Exact category sets avoid double counting
            # when applying combined filters.
            cubes[
                (
                    day,
                    platform,
                    lang,
                    tuple(sorted(rr)),
                    tuple(sorted(tt)),
                    influence
                )
            ] += 1

    finally:
        conn.close()

    simple_fields = [
        "language_counts",
        "region_counts",
        "topic_counts",
        "country_counts",
        "location_counts",
        "influence_language",
        "influence_region",
        "influence_topic",
        "influence_country"
    ]

    result = {
        key: dict(counts[key])
        for key in simple_fields
    }

    matrix_fields = [
        "platform_language",
        "daily_language",
        "platform_region",
        "daily_region",
        "language_region",
        "region_topic",
        "language_topic",
        "platform_topic",
        "daily_topic",
        "platform_country",
        "daily_country",
        "language_country",
        "country_topic",
        "country_region",
        "platform_location",
        "language_location",
        "daily_location",
        "location_topic"
    ]

    for key in matrix_fields:

        result[key] = matrix(
            counts[key]
        )

    result["filter_cells"] = [

        {
            "date": d,
            "platform": p,
            "language": l,
            "regions": list(r),
            "topics": list(t),
            "influence_flag": f,
            "count": n
        }

        for (d, p, l, r, t, f), n
        in sorted(cubes.items())

        if n >= 5
    ]

    result["filter_cells_omitted_posts"] = sum(
        n for n in cubes.values()
        if n < 5
    )

    total = quality["analyzed_posts"]

    quality["region_coverage_percent"] = percentage(
        quality["region_matched"],
        total
    )

    quality["topic_coverage_percent"] = percentage(
        quality["topic_matched"],
        total
    )

    quality["country_coverage_percent"] = percentage(
        quality["country_matched"],
        total
    )

    quality["location_coverage_percent"] = percentage(
        quality["location_matched"],
        total
    )

    quality["language_coverage_percent"] = percentage(
        total - counts["language_counts"]["unknown"],
        total
    )

    result["classification_comparison"] = {

        "baseline": "13.2",

        "current": "13.3",

        "same_dataset": True,

        "overall": comparison_summary(
            comparison, total
        ),

        "by_language": {
            key: comparison_summary(
                value,
                value["posts"]
            )
            for key, value
            in language_comparison.items()
        },

        "by_platform": {
            key: comparison_summary(
                value,
                value["posts"]
            )
            for key, value
            in platform_comparison.items()
        },

        "limitations": [
            "Coverage improvement is not accuracy improvement.",
            "Both rule sets are evaluated on identical posts.",
            "Regional comparison excludes global fallback.",
            "Country and location coverage are independent."
        ]
    }

    result["enrichment_statistics"] = (
        enrichment.statistics()
    )

    result["location_metadata"] = location_metadata

    result.update({

        "analysis_version": "13.3",

        "rules_version": enriched_rules["rules_version"],

        "start_date": start.isoformat(),

        "generated_at": now.isoformat(),

        "quality": dict(quality),

        "platform_quality": {
            key: dict(value)
            for key, value
            in platform_quality.items()
        },

        "region_metadata": {
            key: {
                field: value[field]
                for field in (
                    "label_hu",
                    "label_en",
                    "parent",
                    "latitude",
                    "longitude"
                )
            }
            for key, value
            in enriched_rules["regions"].items()
        },

        "topic_metadata": {
            key: {
                field: value[field]
                for field in (
                    "label_hu",
                    "label_en"
                )
            }
            for key, value
            in enriched_rules["topics"].items()
        },

        "limitations": [
            "Keyword mentions are not verified routes, events or endorsements.",
            "Country mentions do not prove migration-route activity.",
            "Country mentions do not establish author nationality.",
            "Language does not establish author nationality or location.",
            "Multiple regions, countries and topics per post are possible.",
            "Stored language takes precedence over model predictions.",
            "Influence flags are not bot coordination evidence.",
            "Location coordinates represent configured places, not verified events.",
            "Region coordinates are illustrative anchors.",
            "Filter cells below five posts are omitted.",
            "Other aggregate tables can contain small counts.",
            "Collected posts are not a representative social media sample.",
            "Keyword expansion requires manual accuracy validation."
        ]
    })

    # Consistency checks.
    assert sum(
        result["language_counts"].values()
    ) == total

    assert sum(
        value["posts"]
        for value
        in result["platform_quality"].values()
    ) == total

    assert sum(
        quality[key]
        for key in (
            "analyzed_posts",
            "before_start",
            "invalid_or_future_date",
            "excluded_noise",
            "empty_text"
        )
    ) == quality["database_posts"]

    assert sum(
        cell["count"]
        for cell in result["filter_cells"]
    ) + result[
        "filter_cells_omitted_posts"
    ] == total

    assert comparison["posts"] == total

    assert quality["country_matched"] <= total

    assert quality["location_matched"] <= total

    return result


def main():

    parser = argparse.ArgumentParser()

    parser.add_argument(
        "--db",
        default="database/migration_osint_monitor.db"
    )

    parser.add_argument(
        "--rules",
        default=str(
            ROOT / "intelligence_rules.json"
        )
    )

    parser.add_argument(
        "--model",
        required=True
    )

    parser.add_argument(
        "--start-date"
    )

    parser.add_argument(
        "--output",
        default="regional-intelligence.json"
    )

    args = parser.parse_args()

    rules = json.loads(
        Path(args.rules).read_text(
            encoding="utf-8"
        )
    )

    import fasttext

    model = fasttext.load_model(
        args.model
    )

    start = date.fromisoformat(
        args.start_date
        or rules["analysis_start_date"]
    )

    result = analyze(
        args.db,
        rules,
        model,
        start
    )

    target = Path(args.output)

    target.parent.mkdir(
        parents=True,
        exist_ok=True
    )

    temp = target.with_suffix(
        target.suffix + ".tmp"
    )

    temp.write_text(
        json.dumps(
            result,
            ensure_ascii=False,
            indent=2,
            allow_nan=False
        ),
        encoding="utf-8"
    )

    temp.replace(target)

    print(
        json.dumps(
            result["quality"],
            ensure_ascii=False,
            indent=2
        )
    )

    print(
        json.dumps(
            result["classification_comparison"]["overall"],
            ensure_ascii=False,
            indent=2
        )
    )

    print(
        "Regional Intelligence V13.3 completed."
    )


if __name__ == "__main__":
    main()
