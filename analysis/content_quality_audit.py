"""V13.5 Content Quality Audit.

Read-only database analysis, reproducible stratified sampling,
human review processing and automated self-tests.
"""

import argparse
import csv
import hashlib
import html
import json
import os
import random
import sqlite3
import unittest

from collections import Counter, defaultdict
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

from analysis.intelligence_enrichment import IntelligenceEnrichment

from analysis.regional_intelligence import (
    normalize,
    patterns,
    timestamp,
    language_code
)


ROOT = Path(__file__).resolve().parent

VERSION = "13.5"

DEFAULT_SEED = 20261211

PLATFORMS = {
    "x", "reddit", "telegram", "mastodon"
}

SAMPLE_TARGETS = {
    "unclassified_en": 100,
    "unclassified_ru": 50,
    "unclassified_uk": 50,
    "unclassified_ar": 50,
    "unclassified_es": 50,
    "unknown_language": 50,
    "new_topic_match": 75,
    "new_region_match": 75
}

RELEVANCE_VALUES = {
    "direct",
    "indirect",
    "irrelevant",
    "uncertain"
}

LANGUAGE_VALUES = {
    "correct",
    "incorrect",
    "uncertain"
}

CLASSIFICATION_VALUES = {
    "correct",
    "partial",
    "incorrect",
    "missing",
    "not_applicable",
    "uncertain"
}

REVIEW_FIELDS = [
    "relevance",
    "language_review",
    "region_review",
    "topic_review",
    "correct_language",
    "correct_regions",
    "correct_topics",
    "missing_keywords",
    "notes"
]


def percent(numerator, denominator):

    if not denominator:
        return None

    return round(
        100 * numerator / denominator,
        4
    )


def utc_now():

    return datetime.now(
        timezone.utc
    )


def load_rules(path):

    return json.loads(
        Path(path).read_text(
            encoding="utf-8"
        )
    )


def write_json(path, data):

    path = Path(path)

    path.parent.mkdir(
        parents=True,
        exist_ok=True
    )

    temporary = path.with_suffix(
        path.suffix + ".tmp"
    )

    temporary.write_text(
        json.dumps(
            data,
            ensure_ascii=False,
            indent=2,
            allow_nan=False
        ),
        encoding="utf-8"
    )

    temporary.replace(path)


def matrix(counter):

    result = defaultdict(dict)

    for (a, b), count in sorted(
        counter.items()
    ):

        result[a][b] = count

    return dict(result)


def safe_platform(value):

    platform = str(
        value or ""
    ).lower()

    return (
        platform
        if platform in PLATFORMS
        else "other"
    )


def resolve_language(
    text,
    stored_language,
    model,
    config
):

    unknown = set(
        config["unknown_codes"]
    )

    stored = language_code(
        stored_language,
        unknown
    )

    detected = "unknown"

    confidence = None

    if sum(
        char.isalpha()
        for char in text
    ) >= config["minimum_characters"]:

        labels, scores = model.predict(
            text,
            k=1
        )

        if len(labels):

            confidence = float(
                scores[0]
            )

            if confidence >= config[
                "minimum_confidence"
            ]:

                detected = language_code(
                    labels[0].removeprefix(
                        "__label__"
                    ),
                    unknown
                )

    if stored != "unknown":

        selected = stored
        origin = "stored"

    elif detected != "unknown":

        selected = detected
        origin = "detected"

    else:

        selected = "unknown"
        origin = "unknown"

    return {
        "language": selected,
        "origin": origin,
        "stored": stored,
        "detected": detected,
        "confidence": confidence,
        "disagreement": (
            stored != "unknown"
            and detected != "unknown"
            and stored != detected
        )
    }


def sample_groups(record):

    groups = []

    lang = record["language"]

    if not record["topics"]:

        key = f"unclassified_{lang}"

        if key in SAMPLE_TARGETS:

            groups.append(key)

    if lang == "unknown":

        groups.append(
            "unknown_language"
        )

    if (
        not record["old_topics"]
        and record["topics"]
    ):

        groups.append(
            "new_topic_match"
        )

    if (
        not record["old_regions"]
        and record["regions"]
    ):

        groups.append(
            "new_region_match"
        )

    return groups


def select_samples(
    records,
    seed=DEFAULT_SEED,
    targets=None
):

    targets = (
        SAMPLE_TARGETS
        if targets is None
        else targets
    )

    rng = random.Random(seed)

    candidates = defaultdict(list)

    for record in records:

        for group in sample_groups(record):

            if group in targets:

                candidates[group].append(
                    record
                )

    # Small candidate groups are processed first.
    # This reduces losses caused by overlapping groups.
    ordered_groups = sorted(
        targets,
        key=lambda group: (
            len(candidates[group]),
            group
        )
    )

    used = set()

    selected = []

    statistics = {}

    for group in ordered_groups:

        pool = sorted(
            candidates[group],
            key=lambda row: row["id"]
        )

        available = [
            row for row in pool
            if row["id"] not in used
        ]

        target = targets[group]

        count = min(
            target,
            len(available)
        )

        chosen = rng.sample(
            available,
            count
        )

        for row in chosen:

            used.add(row["id"])

            selected.append({
                **row,
                "sample_group": group
            })

        statistics[group] = {
            "target": target,
            "eligible_posts": len(pool),
            "available_after_deduplication": len(available),
            "selected": count,
            "shortfall": target - count
        }

    rng.shuffle(selected)

    for number, row in enumerate(
        selected,
        start=1
    ):

        row["audit_id"] = (
            f"AUD-{number:04d}"
        )

    return selected, statistics


def safe_date(value):
    try: return timestamp(value)
    except (ValueError,TypeError,OverflowError): return None

def query_key(value):
    # Never publish arbitrary query strings or identifiers.
    if value is None or not str(value).strip(): return 'unknown'
    return 'Q-'+hashlib.sha256(str(value).encode()).hexdigest()[:20]

def collection_summary(first,last,now):
    days=sorted(last); first_days=sorted(first)
    gaps=[]
    for a,b in zip(days,days[1:]):
        gap=(date.fromisoformat(b)-date.fromisoformat(a)).days-1
        if gap>0: gaps.append(dict(after=a,before=b,days=gap))
    return dict(first_observed_day=first_days[0] if first_days else None,
        last_observed_day=days[-1] if days else None,
        days_since_last_observation=(now.date()-date.fromisoformat(days[-1])).days if days else None,
        daily_first_collection=dict(sorted(first.items())),daily_last_observation=dict(sorted(last.items())),
        gaps_between_last_observation_days=gaps,
        limitation='Last observation per stored record only; gaps do not prove failed collector runs.')

def coordination_check(path):
    if not Path(path).is_file(): return {'status':'NOT_AVAILABLE'}
    try:
        d=json.loads(Path(path).read_text(encoding='utf-8'))
        n=d['analyzed_posts']; total=d['total_posts']; e=d['extended_network']
        checks={'signal_status':d.get('status')=='SIGNALS_ONLY_NOT_BOT_PROOF',
            'post_totals':isinstance(n,int) and 0<=n<=total,
            'edge_totals':0<=e['cross_platform_edges']<=e['edge_count']<=e['candidate_author_pairs'],
            'platform_edge_totals':sum(e['platform_edges'].values())==e['edge_count']}
        return dict(status='PASS' if all(checks.values()) else 'CHECK_REQUIRED',checks=checks,
            analyzed_posts=n,edge_count=e['edge_count'],
            limitation='Published snapshot may use a different dataset; structural checks only.')
    except (KeyError,ValueError,TypeError,OSError): return {'status':'INVALID_OR_UNSUPPORTED'}

def analyze_database(
    db,
    rules,
    model,
    start,
    collect_samples=False,
    seed=DEFAULT_SEED,
    now=None
):

    now = now or utc_now()

    engine = IntelligenceEnrichment(
        rules
    )

    old_regions = {
        key: patterns(value["keywords"])
        for key, value in rules["regions"].items()
    }

    old_topics = {
        key: patterns(value["keywords"])
        for key, value in rules["topics"].items()
    }

    quality = Counter()

    languages = Counter()

    platforms = defaultdict(Counter)

    language_quality = defaultdict(Counter)

    query_quality = defaultdict(Counter)

    topic_counts = Counter()

    region_counts = Counter()

    country_counts = Counter()

    platform_language = Counter()

    candidates = Counter()

    records = []
    first = defaultdict(Counter)
    last = defaultdict(Counter)
    collection = defaultdict(Counter)
    authors = defaultdict(Counter)
    confidence = defaultdict(Counter)
    queries = defaultdict(Counter)
    first_queries = defaultdict(Counter)
    last_ids = defaultdict(Counter)

    conn = sqlite3.connect(
        Path(db).resolve().as_uri() + "?mode=ro",
        uri=True
    )

    conn.row_factory = sqlite3.Row

    try:

        conn.execute(
            "PRAGMA query_only=ON"
        )

        columns = {
            row[1]
            for row in conn.execute(
                "PRAGMA table_info(collected_posts)"
            )
        }

        required = {
            "id",
            "source",
            "text",
            "language",
            "published_at",
            "is_noise",
            "influence_detected"
        }

        missing = required - columns

        if missing:

            raise ValueError(
                f"Missing database columns: {missing}"
            )

        query_group_column = (
            "first_query_group"
            if "first_query_group" in columns
            else "NULL AS first_query_group"
        )

        optional = ["first_query_id", "last_query_id", "last_search_query",
                    "first_collected_at", "last_collected_at", "collection_count", "author"]
        extra_columns = ", ".join(c if c in columns else "NULL AS " + c for c in optional)
        query = f"""
            SELECT
                id,
                source,
                text,
                language,
                published_at,
                is_noise,
                influence_detected,
                {query_group_column}, {extra_columns}
            FROM collected_posts
            ORDER BY id
        """

        for row in conn.execute(query):

            quality["database_posts"] += 1

            dt = timestamp(
                row["published_at"]
            )

            p = safe_platform(row["source"])
            c = collection[p]
            c["stored_records"] += 1
            f = safe_date(row["first_collected_at"])
            l = safe_date(row["last_collected_at"])
            if f and f <= now:
                first[p][f.date().isoformat()] += 1
            else:
                c["missing_or_invalid_first_collection"] += 1
            if l and l <= now:
                last[p][l.date().isoformat()] += 1
            else:
                c["missing_or_invalid_last_collection"] += 1
            if f and dt and f <= now and dt <= now:
                delay = (f-dt).total_seconds()/86400
                bucket = ("negative" if delay < 0 else "under_1_day" if delay < 1
                          else "1_to_7_days" if delay < 7 else "7_to_30_days" if delay < 30
                          else "30_days_or_more")
                c["publication_delay_" + bucket] += 1
            try:
                count = int(row["collection_count"])
                if count < 1:
                    raise ValueError()
                c["repeat_records"] += int(count > 1)
                c["recorded_collection_count_sum"] += count
            except (TypeError, ValueError):
                c["missing_or_invalid_collection_count"] += 1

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

            text = normalize(
                raw_text
            )

            if not text:

                quality["empty_text"] += 1

                continue

            quality["analyzed_posts"] += 1

            platform = safe_platform(
                row["source"]
            )

            lang_info = resolve_language(
                text,
                row["language"],
                model,
                rules["language_detection"]
            )

            lang = lang_info["language"]

            classified = engine.classify(
                raw_text
            )

            regions = classified["regions"]

            topics = classified["topics"]

            countries = classified["countries"]

            baseline_regions = sorted(
                key
                for key, pattern in old_regions.items()
                if pattern.search(text)
            )

            baseline_topics = sorted(
                key
                for key, pattern in old_topics.items()
                if pattern.search(text)
            )

            query_group = str(
                row["first_query_group"]
                or "unknown"
            )

            if query_group != "Global Migration Monitoring":
                query_group = query_key(query_group)
            if row["author"] and str(row["author"]).strip():
                authors[platform][str(row["author"]).strip()] += 1
            prob = lang_info["confidence"]
            confidence[platform]["not_evaluated" if prob is None else
                "below_threshold" if prob < rules["language_detection"]["minimum_confidence"] else
                "accepted_below_090" if prob < .9 else "090_or_more"] += 1

            influence = bool(
                row["influence_detected"]
            )

            languages[lang] += 1

            platform_language[
                (platform, lang)
            ] += 1

            for target in (
                quality,
                platforms[platform],
                language_quality[lang],
                query_quality[query_group],
                queries[(platform, query_key(row["last_search_query"]))],
                first_queries[(platform, query_key(row["first_query_id"]))],
                last_ids[(platform, query_key(row["last_query_id"]))]
            ):

                target["posts"] += 1

                target[
                    f"language_{lang_info['origin']}"
                ] += 1

                target["language_disagreements"] += int(
                    lang_info["disagreement"]
                )

                target["region_matched"] += int(
                    bool(regions)
                )

                target["topic_matched"] += int(
                    bool(topics)
                )

                target["country_matched"] += int(
                    bool(countries)
                )

                target["region_unmatched"] += int(
                    not regions
                )

                target["topic_unmatched"] += int(
                    not topics
                )

                target["both_unmatched"] += int(
                    not regions and not topics
                )

                target["new_region_match"] += int(
                    bool(regions)
                    and not baseline_regions
                )

                target["new_topic_match"] += int(
                    bool(topics)
                    and not baseline_topics
                )

                target["lost_region_match"] += int(
                    bool(baseline_regions)
                    and not regions
                )

                target["lost_topic_match"] += int(
                    bool(baseline_topics)
                    and not topics
                )

                target["influence_flagged"] += int(
                    influence
                )

                target["short_text"] += int(
                    sum(
                        c.isalpha()
                        for c in text
                    ) < 20
                )

            for region in regions or [
                "GLOBAL"
                if classified["global_context"]
                else "UNKNOWN"
            ]:

                region_counts[region] += 1

            for topic in topics or [
                "uncategorized"
            ]:

                topic_counts[topic] += 1

            for country in countries or [
                "UNKNOWN"
            ]:

                country_counts[country] += 1

            record = {
                "id": row["id"],
                "platform": platform,
                "language": lang,
                "language_origin": lang_info["origin"],
                "stored_language": lang_info["stored"],
                "detected_language": lang_info["detected"],
                "language_confidence": lang_info["confidence"],
                "published_date": dt.date().isoformat(),
                "query_group": query_group,
                "regions": regions,
                "topics": topics,
                "countries": countries,
                "old_regions": baseline_regions,
                "old_topics": baseline_topics,
                "influence_flag": influence
            }

            groups = sample_groups(
                record
            )

            for group in groups:

                candidates[group] += 1

            if groups:
                if collect_samples:
                    record["text"] = raw_text
                records.append(record)

    finally:

        conn.close()

    total = quality["analyzed_posts"]

    assert sum(
        languages.values()
    ) == total

    assert sum(
        quality[key]
        for key in [
            "analyzed_posts",
            "before_start",
            "invalid_or_future_date",
            "excluded_noise",
            "empty_text"
        ]
    ) == quality["database_posts"]

    def summarize(counter):

        result = dict(counter)

        posts = counter["posts"]

        result["region_coverage_percent"] = percent(
            counter["region_matched"],
            posts
        )

        result["topic_coverage_percent"] = percent(
            counter["topic_matched"],
            posts
        )

        result["country_coverage_percent"] = percent(
            counter["country_matched"],
            posts
        )

        result["unknown_language_percent"] = percent(
            counter["language_unknown"],
            posts
        )

        return result

    report = {
        "analysis_version": VERSION,
        "rules_version": engine.rules["rules_version"],
        "generated_at": now.isoformat(),
        "start_date": start.isoformat(),
        "quality": summarize(quality),
        "language_counts": dict(languages),
        "region_counts": dict(region_counts),
        "topic_counts": dict(topic_counts),
        "country_counts": dict(country_counts),
        "platform_quality": {
            key: summarize(value)
            for key, value in platforms.items()
        },
        "language_quality": {
            key: summarize(value)
            for key, value in language_quality.items()
        },
        "query_group_quality": {
            key: summarize(value)
            for key, value in query_quality.items()
        },
        "platform_language": matrix(
            platform_language
        ),
        "sample_candidates": {
            group: {
                "target": target,
                "eligible_posts": candidates[group]
            }
            for group, target in SAMPLE_TARGETS.items()
        },
        "limitations": [
            "Keyword coverage is not classification accuracy.",
            "Unclassified posts are not automatically irrelevant.",
            "Query-group coverage is not measured source relevance.",
            "Stored language takes precedence over model prediction.",
            "Country mentions do not prove author location.",
            "Influence flags do not prove bot coordination.",
            "Sampling groups can overlap before deduplication.",
            "Sample review statistics are not population estimates."
        ]
    }

    def query_rows(data):
        rows = []
        suppressed = Counter()
        for (platform, key), counts in sorted(data.items()):
            if counts["posts"] < 5:
                suppressed[platform] += counts["posts"]
            else:
                rows.append(dict(platform=platform, query_key=key, **summarize(counts)))
        return dict(rows=rows, suppressed_posts=dict(suppressed), minimum_posts=5)

    report["collection_activity"] = {
        p: dict(collection_summary(first[p], last[p], now), **dict(c))
        for p, c in collection.items()
    }
    report["first_query_quality"] = query_rows(first_queries)
    report["last_query_quality"] = query_rows(queries)
    report["last_query_id_quality"] = query_rows(last_ids)
    report["language_confidence"] = {p: dict(c) for p, c in confidence.items()}
    report["source_concentration"] = {}
    for p, c in platforms.items():
        a = authors[p]
        known = sum(a.values())
        top = sorted(a.values(), reverse=True)
        report["source_concentration"][p] = dict(
            known_author_posts=known, unknown_author_posts=c["posts"]-known,
            distinct_authors=len(a),
            top_one_share_percent=percent(sum(top[:1]), known) if len(a)>=5 else None,
            top_ten_share_percent=percent(sum(top[:10]), known) if len(a)>=5 else None)
    selected, stats = select_samples(records, seed=seed)
    report["sample_plan"] = dict(seed=seed, requested=sum(SAMPLE_TARGETS.values()),
        selected=len(selected), groups=stats,
        by_platform=dict(Counter(r["platform"] for r in selected)),
        by_language=dict(Counter(r["language"] for r in selected)),
        human_review_completed=False)
    report["coordination_check"] = coordination_check(ROOT.parent / "bot-coordination.json")
    report["limitations"].extend([
        "Collection timestamps describe stored records, not all collector attempts.",
        "Query attribution is not causal; hashed keys are not anonymous against guessing.",
        "Coordination checks are structural and do not establish bot activity."
    ])
    samples = []

    if collect_samples:

        samples, sampling_statistics = select_samples(
            records,
            seed=seed
        )

        report["sampling"] = {
            "seed": seed,
            "requested": sum(
                SAMPLE_TARGETS.values()
            ),
            "selected": len(samples),
            "groups": sampling_statistics,
            "by_platform": dict(
                Counter(
                    row["platform"]
                    for row in samples
                )
            ),
            "by_language": dict(
                Counter(
                    row["language"]
                    for row in samples
                )
            )
        }

    return report, samples


def require_local_private_export(
    confirmed
):

    if not confirmed:

        raise PermissionError(
            "Raw sample export requires "
            "--allow-private-export"
        )

    if os.environ.get(
        "GITHUB_ACTIONS", ""
    ).lower() == "true":

        raise PermissionError(
            "Raw sample export is disabled "
            "in GitHub Actions."
        )


def csv_safe(value):

    value = str(
        value if value is not None else ""
    )

    # Prevent spreadsheet formula injection.
    if value.lstrip().startswith(
        ("=", "+", "-", "@")
    ) or value.startswith(
        ("\t", "\r", "\n")
    ):

        return "'" + value

    return value


def export_samples(
    samples,
    output,
    confirmed=False
):

    require_local_private_export(
        confirmed
    )

    output = Path(output).resolve()

    # Do not place raw samples inside this repository.
    repository = ROOT.parent.resolve()

    if (
        output == repository
        or repository in output.parents
    ):

        raise PermissionError(
            "Private sample output must be "
            "outside the repository."
        )

    output.mkdir(
        parents=True,
        exist_ok=True
    )

    fields = [
        "audit_id",
        "sample_group",
        "platform",
        "language",
        "language_origin",
        "stored_language",
        "detected_language",
        "language_confidence",
        "published_date",
        "query_group",
        "regions",
        "topics",
        "countries",
        "old_regions",
        "old_topics",
        "influence_flag",
        "text"
    ] + REVIEW_FIELDS

    target = output / "content-quality-review.csv"

    # Exclusive creation prevents accidental overwriting
    # of completed human reviews.
    with target.open(
        "x",
        encoding="utf-8-sig",
        newline=""
    ) as file:

        writer = csv.DictWriter(
            file,
            fieldnames=fields
        )

        writer.writeheader()

        for sample in samples:

            row = {}

            for field in fields:

                value = sample.get(
                    field, ""
                )

                if isinstance(value, list):

                    value = " | ".join(
                        value
                    )

                row[field] = csv_safe(
                    value
                )

            writer.writerow(row)

    return target


def review_statistics(rows):

    relevance = Counter()

    language = Counter()

    regions = Counter()

    topics = Counter()

    relevant_missing_topics = 0

    relevant_missing_regions = 0

    relevant_count = 0

    relevant_topic_evaluated = 0

    relevant_region_evaluated = 0

    for row in rows:

        rel = row["relevance"]

        relevance[rel] += 1

        language[
            row["language_review"]
        ] += 1

        regions[
            row["region_review"]
        ] += 1

        topics[
            row["topic_review"]
        ] += 1

        if rel in {
            "direct",
            "indirect"
        }:

            relevant_count += 1

            if row["topic_review"] not in {
                "uncertain",
                "not_applicable"
            }:

                relevant_topic_evaluated += 1

                relevant_missing_topics += int(
                    row["topic_review"] == "missing"
                )

            if row["region_review"] not in {
                "uncertain",
                "not_applicable"
            }:

                relevant_region_evaluated += 1

                relevant_missing_regions += int(
                    row["region_review"] == "missing"
                )

    total = len(rows)

    relevance_evaluated = (
        total - relevance["uncertain"]
    )

    language_evaluated = (
        language["correct"]
        + language["incorrect"]
    )

    region_predictions = sum(
        regions[key]
        for key in [
            "correct",
            "partial",
            "incorrect"
        ]
    )

    topic_predictions = sum(
        topics[key]
        for key in [
            "correct",
            "partial",
            "incorrect"
        ]
    )

    return {
        "reviewed_posts": total,
        "relevance_counts": dict(relevance),
        "language_review_counts": dict(language),
        "region_review_counts": dict(regions),
        "topic_review_counts": dict(topics),
        "relevance_evaluated": relevance_evaluated,
        "relevant_posts": relevant_count,
        "sample_relevance_percent": percent(
            relevant_count,
            relevance_evaluated
        ),
        "language_evaluated": language_evaluated,
        "language_accuracy_percent": percent(
            language["correct"],
            language_evaluated
        ),
        "region_predictions_evaluated": region_predictions,
        "region_fully_correct_percent": percent(
            regions["correct"],
            region_predictions
        ),
        "topic_predictions_evaluated": topic_predictions,
        "topic_fully_correct_percent": percent(
            topics["correct"],
            topic_predictions
        ),
        "relevant_missing_topics": relevant_missing_topics,
        "relevant_topic_evaluated": relevant_topic_evaluated,
        "relevant_missing_topic_percent": percent(
            relevant_missing_topics,
            relevant_topic_evaluated
        ),
        "relevant_missing_regions": relevant_missing_regions,
        "relevant_region_evaluated": relevant_region_evaluated,
        "relevant_missing_region_percent": percent(
            relevant_missing_regions,
            relevant_region_evaluated
        )
    }


def process_reviews(path):

    reviewed = []

    pending = 0

    seen = set()

    groups = defaultdict(list)

    platforms = defaultdict(list)

    languages = defaultdict(list)

    with Path(path).open(
        encoding="utf-8-sig",
        newline=""
    ) as file:

        reader = csv.DictReader(file)

        required = {
            "audit_id",
            "sample_group",
            "platform",
            "language",
            "relevance",
            "language_review",
            "region_review",
            "topic_review"
        }

        missing = required - set(
            reader.fieldnames or []
        )

        if missing:

            raise ValueError(
                f"Missing review columns: {missing}"
            )

        for row in reader:

            audit_id = row["audit_id"]

            if not audit_id or audit_id in seen:

                raise ValueError(
                    "Missing or duplicate audit ID"
                )

            seen.add(audit_id)

            for field in [
                "relevance",
                "language_review",
                "region_review",
                "topic_review"
            ]:

                row[field] = (
                    row[field] or ""
                ).strip().lower()

            if not all(
                row[field]
                for field in [
                    "relevance",
                    "language_review",
                    "region_review",
                    "topic_review"
                ]
            ):

                pending += 1

                continue

            validations = {
                "relevance": RELEVANCE_VALUES,
                "language_review": LANGUAGE_VALUES,
                "region_review": CLASSIFICATION_VALUES,
                "topic_review": CLASSIFICATION_VALUES
            }

            for field, allowed in validations.items():

                if row[field] not in allowed:

                    raise ValueError(
                        f"{audit_id}: invalid {field}"
                    )

            # Only review labels are retained.
            clean = {
                key: row[key]
                for key in required
                if key != "audit_id"
            }

            reviewed.append(clean)

            groups[
                clean["sample_group"]
            ].append(clean)

            platforms[
                clean["platform"]
            ].append(clean)

            languages[
                clean["language"]
            ].append(clean)

    return {
        "analysis_version": VERSION,
        "generated_at": utc_now().isoformat(),
        "total_sample_rows": len(seen),
        "pending_reviews": pending,
        "completed_reviews": len(reviewed),
        "overall": review_statistics(
            reviewed
        ),
        "by_sample_group": {
            key: review_statistics(value)
            for key, value in groups.items()
        },
        "by_platform": {
            key: review_statistics(value)
            for key, value in platforms.items()
        },
        "by_language": {
            key: review_statistics(value)
            for key, value in languages.items()
        },
        "limitations": [
            "Results describe reviewed samples only.",
            "Sampling groups are not population-proportional.",
            "Overall sample percentages are not population estimates.",
            "Partial classifications are reported separately.",
            "Uncertain and not-applicable reviews are excluded from relevant denominators.",
            "No raw text, identifiers or reviewer notes are exported."
        ]
    }


def generate_report(
    audit_path,
    review_path=None
):

    audit = load_rules(
        audit_path
    )

    result = {
        "analysis_version": VERSION,
        "generated_at": utc_now().isoformat(),
        "database_quality": audit,
        "human_review_available": False
    }

    if review_path:

        result["human_review"] = load_rules(
            review_path
        )

        result["human_review_available"] = True

    return result


def file_checksum(path):

    digest = hashlib.sha256()

    with Path(path).open("rb") as file:

        for chunk in iter(
            lambda: file.read(1024 * 1024),
            b""
        ):

            digest.update(chunk)

    return digest.hexdigest()


class AuditSelfTests(unittest.TestCase):

    def test_percentage(self):

        self.assertEqual(
            percent(25, 100),
            25.0
        )

    def test_empty_denominator(self):

        self.assertIsNone(
            percent(0, 0)
        )

    def test_sample_groups(self):

        record = {
            "language": "ru",
            "topics": [],
            "regions": [],
            "old_topics": [],
            "old_regions": []
        }

        self.assertIn(
            "unclassified_ru",
            sample_groups(record)
        )

    def test_new_topic(self):

        record = {
            "language": "en",
            "topics": ["migration_policy"],
            "regions": [],
            "old_topics": [],
            "old_regions": []
        }

        self.assertIn(
            "new_topic_match",
            sample_groups(record)
        )

    def test_new_region(self):

        record = {
            "language": "en",
            "topics": [],
            "regions": ["WESTERN_BALKANS"],
            "old_topics": [],
            "old_regions": []
        }

        self.assertIn(
            "new_region_match",
            sample_groups(record)
        )

    def test_reproducible_sampling(self):

        records = [
            {
                "id": i,
                "language": "en",
                "topics": [],
                "regions": [],
                "old_topics": [],
                "old_regions": []
            }
            for i in range(200)
        ]

        first, _ = select_samples(
            records,
            seed=123
        )

        second, _ = select_samples(
            records,
            seed=123
        )

        self.assertEqual(
            first,
            second
        )

    def test_no_duplicate_samples(self):

        records = [
            {
                "id": i,
                "language": "en",
                "topics": [],
                "regions": ["WESTERN_BALKANS"],
                "old_topics": [],
                "old_regions": []
            }
            for i in range(200)
        ]

        selected, _ = select_samples(
            records
        )

        ids = [
            row["id"]
            for row in selected
        ]

        self.assertEqual(
            len(ids),
            len(set(ids))
        )

    def test_insufficient_candidates(self):

        selected, stats = select_samples(
            []
        )

        self.assertEqual(
            len(selected),
            0
        )

        self.assertEqual(
            stats["unclassified_en"]["shortfall"],
            100
        )

    def test_private_export_blocked(self):

        with self.assertRaises(
            PermissionError
        ):

            require_local_private_export(
                False
            )

    def test_github_export_blocked(self):

        from unittest.mock import patch

        with patch.dict(
            os.environ,
            {"GITHUB_ACTIONS": "true"}
        ):

            with self.assertRaises(
                PermissionError
            ):

                require_local_private_export(
                    True
                )

    def test_csv_formula_protection(self):

        self.assertEqual(
            csv_safe("=1+1"),
            "'=1+1"
        )

    def test_review_statistics(self):

        rows = [
            {
                "relevance": "direct",
                "language_review": "correct",
                "region_review": "correct",
                "topic_review": "missing"
            },
            {
                "relevance": "irrelevant",
                "language_review": "correct",
                "region_review": "incorrect",
                "topic_review": "incorrect"
            }
        ]

        result = review_statistics(
            rows
        )

        self.assertEqual(
            result["sample_relevance_percent"],
            50.0
        )

        self.assertEqual(
            result["language_accuracy_percent"],
            100.0
        )

        self.assertEqual(
            result["region_fully_correct_percent"],
            50.0
        )

        self.assertEqual(
            result["relevant_missing_topic_percent"],
            100.0
        )

    def test_empty_review(self):

        result = review_statistics(
            []
        )

        self.assertIsNone(
            result["sample_relevance_percent"]
        )


class ExtendedAuditSelfTests(AuditSelfTests):
    def test_collection_gap(self):
        result = collection_summary(Counter({"2026-12-01": 1}),
            Counter({"2026-12-01": 1, "2026-12-04": 2}),
            datetime(2026, 12, 5, tzinfo=timezone.utc))
        self.assertEqual(result["gaps_between_last_observation_days"][0]["days"], 2)
        self.assertEqual(result["days_since_last_observation"], 1)

    def test_query_key(self):
        self.assertEqual(query_key(None), "unknown")
        self.assertEqual(query_key("example"), query_key("example"))
        self.assertNotIn("example", query_key("example"))


def run_self_tests():

    suite = unittest.defaultTestLoader.loadTestsFromTestCase(
        ExtendedAuditSelfTests
    )

    result = unittest.TextTestRunner(
        verbosity=2
    ).run(suite)

    if not result.wasSuccessful():

        raise SystemExit(1)


def main():

    parser = argparse.ArgumentParser()

    parser.add_argument(
        "--self-test",
        action="store_true"
    )

    parser.add_argument(
        "--mode",
        choices=[
            "audit",
            "sample",
            "review",
            "report"
        ],
        default="audit"
    )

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
        "--model"
    )

    parser.add_argument(
        "--start-date"
    )

    parser.add_argument(
        "--seed",
        type=int,
        default=DEFAULT_SEED
    )

    parser.add_argument(
        "--output",
        default="content-quality-audit.json"
    )

    parser.add_argument(
        "--private-output"
    )

    parser.add_argument(
        "--allow-private-export",
        action="store_true"
    )

    parser.add_argument(
        "--review-input"
    )

    parser.add_argument(
        "--audit-input"
    )

    args = parser.parse_args()

    if args.self_test:

        run_self_tests()

        return

    if args.mode == "review":

        if not args.review_input:

            parser.error(
                "--review-input is required"
            )

        result = process_reviews(
            args.review_input
        )

        write_json(
            args.output,
            result
        )

        print(
            "Human review processing completed."
        )

        return

    if args.mode == "report":

        if not args.audit_input:

            parser.error(
                "--audit-input is required"
            )

        result = generate_report(
            args.audit_input,
            args.review_input
        )

        write_json(
            args.output,
            result
        )

        print(
            "Combined report completed."
        )

        return

    if not args.model:

        parser.error(
            "--model is required for audit and sample modes"
        )

    if args.mode == "sample":

        require_local_private_export(
            args.allow_private_export
        )

        if not args.private_output:

            parser.error(
                "--private-output is required"
            )

    rules = load_rules(
        args.rules
    )

    start = date.fromisoformat(
        args.start_date
        or rules["analysis_start_date"]
    )

    import fasttext

    model = fasttext.load_model(
        args.model
    )

    checksum_before = file_checksum(
        args.db
    )

    report, samples = analyze_database(
        args.db,
        rules,
        model,
        start,
        collect_samples=(
            args.mode == "sample"
        ),
        seed=args.seed
    )

    checksum_after = file_checksum(
        args.db
    )

    if checksum_before != checksum_after:

        raise RuntimeError(
            "Database checksum changed during audit."
        )

    report["database_unchanged"] = True

    report["database_sha256"] = checksum_after

    if args.mode == "sample":

        sample_path = export_samples(
            samples,
            args.private_output,
            confirmed=args.allow_private_export
        )

        print(
            "Private review file:",
            sample_path
        )

    write_json(
        args.output,
        report
    )

    print(
        json.dumps(
            report["quality"],
            ensure_ascii=False,
            indent=2
        )
    )

    print(
        f"Content Quality Audit V{VERSION} completed."
    )


if __name__ == "__main__":

    main()
