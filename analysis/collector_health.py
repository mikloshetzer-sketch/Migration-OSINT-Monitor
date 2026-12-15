"""Aggregate collector telemetry. No post text or personal identifiers persisted.
Caller owns the SQLAlchemy transaction. Missing measurements remain NULL.
"""
from datetime import datetime, timezone
from hashlib import sha256
import json
from time import monotonic

from database.models import CollectorHealthRun, CollectorQueryStat

PLATFORMS = ('X', 'REDDIT', 'MASTODON', 'TELEGRAM')
METRICS = ('request_count', 'http_errors', 'rate_limit_errors', 'cache_hits')


def utcnow():
    return datetime.now(timezone.utc).replace(tzinfo=None)


def digest(value):
    return sha256(json.dumps(value, sort_keys=True, ensure_ascii=False,
                             default=str).encode('utf-8')).hexdigest()


def post_key(post):
    value = post.get('post_id') or post.get('source_post_id') or post.get('url')
    return str(value) if value else digest(post.get('text') or '') if post.get('text') else None


class CollectorHealth:
    def __init__(self, run_id, queries):
        self.run_id = run_id
        self.config_hash = digest(queries)
        self.rows = {}
        self.seen = {p: set() for p in PLATFORMS}
        self.quality = {p: {} for p in PLATFORMS}

    def start(self, platform, query, effective_query, limit, max_pages):
        platform = platform.upper()
        if platform not in PLATFORMS:
            raise ValueError('Unknown platform')
        return dict(platform=platform, query_id=query['id'],
                    query_group=query.get('query_group'), region=query.get('region'),
                    configured_languages_json=json.dumps(query.get('languages') or []),
                    monitoring_type=query.get('monitoring_type'),
                    query_hash=digest(effective_query), configured_limit=limit,
                    configured_max_pages=max_pages, started_at=utcnow(), _clock=monotonic())

    def finish(self, token, posts=None, *, failed=False, skipped=False,
               diagnostics=None, error_code=None):
        row = dict(token)
        clock = row.pop('_clock')
        platform = row['platform']
        key = (platform, row['query_id'])
        if key in self.rows:
            raise ValueError('Query telemetry already recorded')
        diagnostics = diagnostics or {}
        row.update(completed_at=utcnow(), duration_seconds=round(monotonic()-clock, 3))
        for metric in METRICS:
            value = diagnostics.get(metric)
            row[metric] = value if type(value) is int and value >= 0 else None
        row['error_code'] = error_code if error_code in {'HTTP_404','HTTP_429','HTTP_ERROR','COLLECTOR_EXCEPTION','ACCESS_DENIED','TIMEOUT'} else None
        posts = list(posts or [])
        keys = set()
        if not skipped:
            for post in posts:
                k = post_key(post)
                if k is None:
                    continue
                keys.add(k)
                self.quality[platform][k] = (not bool(post.get('language')), not bool(post.get('published_at')))
        row['posts_returned'] = None if skipped else len(posts)
        row['unique_within_query'] = None if skipped else len(keys)
        row['first_seen_in_run'] = None if skipped else len(keys-self.seen[platform])
        self.seen[platform].update(keys)
        has_errors = bool(row['http_errors'] or row['rate_limit_errors'] or row['error_code'])
        row['status'] = ('SKIPPED' if skipped else 'PARTIAL' if posts and (failed or has_errors)
                         else 'FAILED' if failed or has_errors else 'SUCCESS' if posts
                         else 'EMPTY_UNVERIFIED' if not diagnostics else 'EMPTY')
        self.rows[key] = row

    def persist(self, session):
        """Upsert measured summaries; caller commits. Call once after collection."""
        for row in self.rows.values():
            obj = session.query(CollectorQueryStat).filter_by(run_id=self.run_id,
                    platform=row['platform'], query_id=row['query_id']).one_or_none()
            if obj is None:
                obj = CollectorQueryStat(run_id=self.run_id)
                session.add(obj)
            for k,v in row.items():
                setattr(obj,k,v)
        for platform in PLATFORMS:
            rows = [r for r in self.rows.values() if r['platform']==platform]
            active = [r for r in rows if r['status']!='SKIPPED']
            statuses = [r['status'] for r in active]
            status = ('UNKNOWN' if not rows else 'SKIPPED' if not active else
                      'FAILED' if all(s=='FAILED' for s in statuses) else
                      'PARTIAL' if any(s in ('FAILED','PARTIAL') for s in statuses) else
                      'SUCCESS' if 'SUCCESS' in statuses else 'EMPTY_UNVERIFIED' if 'EMPTY_UNVERIFIED' in statuses else 'EMPTY')
            obj = session.query(CollectorHealthRun).filter_by(run_id=self.run_id,platform=platform).one_or_none()
            if obj is None:
                obj = CollectorHealthRun(run_id=self.run_id,platform=platform)
                session.add(obj)
            obj.status = status
            obj.config_hash = self.config_hash
            obj.queries_attempted = len(active) if rows else None
            obj.queries_skipped = len(rows)-len(active) if rows else None
            obj.queries_succeeded = sum(s in ('SUCCESS','EMPTY') for s in statuses) if rows else None
            obj.queries_empty = sum(s in ('EMPTY','EMPTY_UNVERIFIED') for s in statuses) if rows else None
            obj.queries_failed = sum(s in ('FAILED','PARTIAL') for s in statuses) if rows else None
            obj.started_at = min((r['started_at'] for r in active),default=None)
            obj.completed_at = max((r['completed_at'] for r in active),default=None)
            obj.duration_seconds = round(sum(r['duration_seconds'] for r in active),3) if active else None
            obj.posts_returned = sum(r['posts_returned'] for r in active) if active else None
            obj.unique_posts = len(self.seen[platform]) if active else None
            obj.missing_language_posts = sum(v[0] for v in self.quality[platform].values()) if active else None
            obj.missing_timestamp_posts = sum(v[1] for v in self.quality[platform].values()) if active else None
            for metric in METRICS:
                values = [r[metric] for r in active]
                setattr(obj,metric,sum(values) if values and all(v is not None for v in values) else None)
        session.flush()
