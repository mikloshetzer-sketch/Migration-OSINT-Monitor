"""Daily orchestration for the existing narrative engine; read-only aggregate metrics."""
import argparse
import json
import os
import sqlite3
from contextlib import closing
from datetime import datetime, timedelta, timezone
from pathlib import Path

RECOVERY_AGE = timedelta(hours=20)
PLATFORMS = ("x", "reddit", "mastodon", "telegram", "facebook")


def utc(value):
    try:
        dt = datetime.fromisoformat(value.replace("Z", "+00:00"))
        return dt.astimezone(timezone.utc) if dt.tzinfo else None
    except (ValueError, TypeError, AttributeError):
        return None


def load(path):
    if not path.exists():
        return {}
    with path.open(encoding="utf-8") as f:
        return json.load(f)


def latest_archive(directory, now):
    candidates = []
    for path in directory.glob("????-??-??.json"):
        try:
            day = datetime.strptime(path.stem, "%Y-%m-%d").date().isoformat()
            doc = load(path)
            stamp = utc(doc.get("generated_at"))
            if doc.get("snapshot_date") == day and stamp and stamp <= now:
                candidates.append((stamp, day))
        except (ValueError, OSError, TypeError, AttributeError):
            continue
    return max(candidates, default=(None, ""))


def decision(event, previous, archive, now, collection_time=None):
    """No duplicate processing solely due to a delayed/noon upstream run."""
    archive_time, day = archive
    last = utc(previous.get("generated_at"))
    # Future/broken timestamps must not suppress recovery indefinitely.
    if last and last > now:
        last = None
    watermark = utc(previous.get("daily_health", {}).get("source", {}).get("checked_at")) or last
    archive_pending = archive_time is not None and (watermark is None or archive_time > watermark)
    if event == "workflow_dispatch":
        return True, "manual", day
    if collection_time and collection_time <= now and (watermark is None or collection_time > watermark):
        return True, "new_collection", day
    if archive_pending:
        return True, "new_archive", day
    if event == "schedule" and (last is None or now - last >= RECOVERY_AGE):
        return True, "recovery", day
    return False, "recent_analysis" if last else "no_new_archive", day


def source_summary(path, previous):
    """No post text, URLs, author identifiers or per-post output."""
    with closing(sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True)) as db:
        cols = {r[1] for r in db.execute("PRAGMA table_info(collected_posts)")}
        required = {"source", "first_collected_at", "last_collected_at"}
        if not required <= cols:
            raise ValueError("Missing source snapshot columns")
        total, first, last = db.execute("""
            SELECT count(*), max(julianday(first_collected_at)),
                   max(julianday(last_collected_at)) FROM collected_posts
        """).fetchone()
        if total == 0:
            raise ValueError("Empty database snapshot")
        def iso(jd):
            return datetime.fromtimestamp((jd - 2440587.5) * 86400, timezone.utc).isoformat(timespec="milliseconds") if jd is not None else None
        by_platform = dict(db.execute("SELECT lower(trim(source)), count(*) FROM collected_posts GROUP BY lower(trim(source))"))
        result = {
            "records": total,
            "checked_at": datetime.now(timezone.utc).isoformat(),
            "latest_first_seen_at": iso(first),
            "latest_collected_at": iso(last),
            "platform_records": {p: by_platform.get(p, 0) for p in PLATFORMS},
            "other_records": total - sum(by_platform.get(p, 0) for p in PLATFORMS),
            "new_first_seen_since_previous_watermark": None,
        }
        old = previous.get("daily_health", {}).get("source", {})
        # Keep the Julian date as numeric so repeated conversions do not shift the watermark.
        result["first_seen_watermark_jd"] = first
        prior = old.get("first_seen_watermark_jd")
        if isinstance(prior, (int, float)) and first is not None and prior <= first:
            result["new_first_seen_since_previous_watermark"] = db.execute(
                "SELECT count(*) FROM collected_posts WHERE julianday(first_collected_at)>?", (prior,)
            ).fetchone()[0]
        return result


def make_health(timeline, source, comparison, previous, event, reason, cache_key, run_id):
    c = timeline["corpus_topic_summary"]
    eligible = c["source_eligible_keys"]
    vectors = c["compatible_vector_posts"]
    if not 0 <= vectors <= eligible <= source["records"]:
        raise ValueError("Inconsistent source/corpus totals")
    old_source = previous.get("daily_health", {}).get("source", {})
    # Refuse to replace a validated snapshot with an older restored database.
    old_last = utc(old_source.get("latest_collected_at"))
    new_last = utc(source.get("latest_collected_at"))
    if old_last and (not new_last or new_last < old_last):
        raise ValueError("Source cache older than last published analysis")
    return {
        "schema_version": 1,
        "run_id": str(run_id),
        "trigger": event,
        "reason": reason,
        "source_cache_key": cache_key,
        "source": source,
        "comparison": {
            "eligible_engine_keys": comparison["eligible_engine_keys"],
            "processed_this_run": comparison["processed"],
            "new_embeddings": comparison["new_embeddings"],
            "comparisons_this_run": comparison["comparisons"],
            "pending_after_run": 0,
        },
        "classification": {
            "eligible": eligible,
            "with_vector": vectors,
            "without_current_vector": eligible - vectors,
            "classified": c["classified"],
            "unclassified_with_vector": c["unclassified_with_vector"],
        },
        "groups": timeline["clusters"],
        "cross_platform_groups": timeline["cross_platform_clusters"],
        "completed_at": datetime.now(timezone.utc).isoformat(),
    }


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("command", choices=["gate", "source", "attach"])
    args = parser.parse_args()
    previous = load(Path("narrative-timelines.json"))
    temp = Path(os.environ["RUNNER_TEMP"])
    if args.command == "gate":
        now = datetime.now(timezone.utc)
        event = os.environ["EVENT_NAME"]
        allowed, reason, day = decision(event, previous, latest_archive(Path("bot-coordination-history"), now), now, utc(load(Path("collector-health.json")).get("generated_at")))
        with open(os.environ["GITHUB_OUTPUT"], "a") as out:
            out.write(f"allowed={str(allowed).lower()}\nmanual={str(event == 'workflow_dispatch').lower()}\nday={day}\nreason={reason}\n")
        print(f"Allowed: {allowed}; reason: {reason}; latest archive: {day or 'none'}")
    elif args.command == "source":
        key = os.environ.get("SOURCE_CACHE_KEY", "")
        if not key.startswith("migration-osint-db-"):
            raise ValueError("No matching migration database cache restored")
        if os.environ.get("GATE_REASON") == "new_collection" and key == previous.get("daily_health", {}).get("source_cache_key"):
            raise ValueError("New collection signalled but latest database cache is unchanged; retry after collector completes")
        summary = source_summary(Path("database/migration_osint_monitor.db"), previous)
        old_last = utc(previous.get("daily_health", {}).get("source", {}).get("latest_collected_at"))
        new_last = utc(summary.get("latest_collected_at"))
        if old_last and (not new_last or new_last < old_last):
            raise ValueError("Source cache older than last published analysis")
        (temp / "narrative-source-metrics.json").write_text(json.dumps(summary, allow_nan=False))
        print(json.dumps(summary, allow_nan=False))
    else:
        path = temp / "narrative-timelines.json"
        timeline = load(path)
        source = load(temp / "narrative-source-metrics.json")
        comparison = load(temp / "narrative-comparison-metrics.json")
        timeline["daily_health"] = make_health(timeline, source, comparison, previous,
            os.environ["EVENT_NAME"], os.environ["GATE_REASON"], os.environ["SOURCE_CACHE_KEY"], os.environ["GITHUB_RUN_ID"])
        path.write_text(json.dumps(timeline, ensure_ascii=False, allow_nan=False), encoding="utf-8")
        print(json.dumps(timeline["daily_health"], ensure_ascii=False))


if __name__ == "__main__":
    main()
