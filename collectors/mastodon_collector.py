"""
Migration OSINT Monitor

File:
mastodon_collector.py

Description:
Mastodon RSS/Atom collector for recent migration-related posts.

This collector uses public Mastodon hashtag RSS feeds and does not
require OAuth credentials.

The collector is designed for the Migration OSINT Monitor and returns
normalized post dictionaries compatible with the same analysis
pipeline used for X and Reddit posts.

Key design:

1. Accept one migration-related logical query.
2. Convert the query into Mastodon-friendly hashtag candidates.
3. Read those hashtag feeds from several configurable Mastodon
   instances.
4. Merge and deduplicate the results.
5. Return normalized Mastodon posts.

Important:
Mastodon is federated. One instance does not represent the whole
network. Using several public instances improves coverage, while the
downstream analytical pipeline remains responsible for relevance,
noise filtering and event/influence classification.
"""

import hashlib
import html
import os
import re
import time
import unicodedata
import requests
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List, Optional, Tuple
from urllib.parse import quote

import feedparser
from dateutil import parser as date_parser


class MastodonCollector:
    """
    Collects recent Mastodon posts using public hashtag RSS feeds.
    """

    VERSION = "2.1.0"

    USER_AGENT = (
        "MigrationOSINTMonitor/2.1.0 "
        "(public Mastodon RSS OSINT research collector)"
    )

    # Public instances used when MASTODON_INSTANCES is not configured.
    # This is deliberately small. Coverage can be expanded later without
    # changing collector logic.
    DEFAULT_INSTANCES = [
        "mastodon.social",
        "mstdn.social",
    ]

    # Maximum number of hashtags generated from one logical query.
    MAX_HASHTAGS = 18

    # Maximum entries accepted from one individual hashtag/instance feed.
    PER_FEED_RESULT_LIMIT = 10

    # Live early-warning window. Public hashtag feeds can contain old posts.
    DEFAULT_MAX_POST_AGE_HOURS = 72

    # Terms that strongly indicate human migration and also work reasonably
    # well as Mastodon hashtags.
    MIGRATION_HASHTAGS = [
        "migration",
        "migrant",
        "migrants",
        "refugee",
        "refugees",
        "asylum",
        "immigration",
        "immigrant",
        "immigrants",
    ]

    # Operational-topic terms that may occur in the monitor's logical queries.
    TOPIC_HASHTAGS = [
        "border",
        "crossing",
        "route",
        "checkpoint",
        "patrol",
        "boat",
        "vessel",
        "sea",
        "rescue",
        "smuggling",
        "smuggler",
        "trafficking",
        "transport",
        "arrival",
        "departures",
        "deportation",
        "deportations",
    ]

    # A small multilingual layer for global monitoring.
    MULTILINGUAL_HASHTAGS = [
        "migración",
        "migracion",
        "migrantes",
        "refugiados",
        "réfugiés",
        "migranti",
        "immigrazione",
        "asilo",
    ]

    def __init__(
        self,
        instances: Optional[List[str]] = None,
    ):
        """
        Initializes the public RSS collector.

        Instances may be supplied directly or through the optional
        MASTODON_INSTANCES environment variable as a comma-separated list.
        No secret is required.
        """

        self._last_health = {}
        self._health = None
        self._feed_health = {}
        self._feed_cache = {}
        self._blocked_hosts = set()
        self._session = requests.Session()
        self._last_request = 0.0
        feedparser.USER_AGENT = self.USER_AGENT

        configured_instances = (
            instances
            or self._instances_from_environment()
            or self.DEFAULT_INSTANCES
        )

        self.instances = self._normalize_instances(
            configured_instances
        )

        if not self.instances:
            self.instances = list(
                self.DEFAULT_INSTANCES
            )

        self.max_post_age_hours = (
            self._max_post_age_from_environment()
        )

    # ======================================================
    # CONFIGURATION
    # ======================================================

    def is_configured(self) -> bool:
        """
        Public Mastodon RSS feeds do not require OAuth credentials.
        """
        return bool(
            self.instances
        )

    def _max_post_age_from_environment(
        self,
    ) -> int:
        """
        Optional env:
            MASTODON_MAX_POST_AGE_HOURS

        Default:
            72
        """
        raw = os.getenv(
            "MASTODON_MAX_POST_AGE_HOURS",
            "",
        ).strip()

        if not raw:
            return self.DEFAULT_MAX_POST_AGE_HOURS

        try:
            value = int(raw)
        except (TypeError, ValueError):
            return self.DEFAULT_MAX_POST_AGE_HOURS

        return max(
            1,
            min(
                value,
                24 * 30,
            ),
        )

    def _instances_from_environment(
        self,
    ) -> List[str]:
        """
        Reads optional comma-separated MASTODON_INSTANCES.

        Example:
            MASTODON_INSTANCES=mastodon.social,mstdn.social
        """

        raw = os.getenv(
            "MASTODON_INSTANCES",
            "",
        ).strip()

        if not raw:
            return []

        return [
            item.strip()
            for item in raw.split(",")
            if item.strip()
        ]

    def _normalize_instances(
        self,
        instances: List[str],
    ) -> List[str]:
        """
        Normalizes instance hostnames and removes duplicates.
        """

        normalized: List[str] = []

        for instance in instances:

            value = str(
                instance
            ).strip()

            if not value:
                continue

            value = re.sub(
                r"^https?://",
                "",
                value,
                flags=re.IGNORECASE,
            )

            value = value.strip(
                "/"
            )

            if not value:
                continue

            if value not in normalized:
                normalized.append(
                    value
                )

        return normalized

    # ======================================================
    # PUBLIC SEARCH
    # ======================================================

    def get_health_diagnostics(self) -> Dict[str, Any]:
        """Return aggregate telemetry for the latest logical search."""
        import copy
        return copy.deepcopy(self._last_health)

    def _count(self, key, amount=1, host=None):
        if self._health is not None:
            self._health[key] = self._health.get(key, 0) + amount
            if host is not None:
                bucket = self._health['instances'].setdefault(host, {})
                bucket[key] = bucket.get(key, 0) + amount

    def search_recent(self, query: str, max_results: int = 100,
                      max_pages: Optional[int] = None) -> List[Dict[str, Any]]:
        started = time.monotonic()
        self._last_health = {}
        self._health = dict(request_count=0, http_errors=0, rate_limit_errors=0,
                            cache_hits=0, network_errors=0, request_duration_ms=0,
                            invalid_feeds=0, valid_feeds=0, empty_feeds=0,
                            skipped_requests=0, query_rejected=0, stale_rejected=0,
                            duplicates_removed=0, cached_failures=0, instances={},
                            collector_version=self.VERSION, error_code=None)
        posts = []
        try:
            posts = self._search_recent_impl(query, max_results, max_pages)
            return posts
        except Exception:
            self._health['error_code'] = 'COLLECTOR_EXCEPTION'
            raise
        finally:
            h = self._health
            if not h['error_code']:
                if h['rate_limit_errors'] or h['skipped_requests']:
                    h['error_code'] = 'HTTP_429'
                elif h['http_errors'] or h['cached_failures']:
                    h['error_code'] = 'HTTP_ERROR'
                elif h['network_errors'] or h['invalid_feeds']:
                    h['error_code'] = 'COLLECTOR_EXCEPTION'
            h['failed'] = bool(h['error_code'])
            h['duration_seconds'] = round(time.monotonic()-started, 3)
            h['posts_returned'] = len(posts)
            for post in posts:
                host = post.get('mastodon_instance')
                if host:
                    bucket = h['instances'].setdefault(host, {})
                    bucket['posts_returned'] = bucket.get('posts_returned', 0) + 1
            self._last_health = h
            self._health = None

    def _search_recent_impl(
        self,
        query: str,
        max_results: int = 100,
        max_pages: Optional[int] = None,
    ) -> List[Dict[str, Any]]:
        """
        Searches recent Mastodon posts through public hashtag RSS feeds.

        The method keeps the same signature as XCollector and RedditCollector
        so main.py can treat all collectors consistently.

        Args:
            query:
                Migration-related logical search query.

            max_results:
                Maximum number of unique normalized Mastodon posts returned.

            max_pages:
                Accepted for interface compatibility. RSS feeds do not use
                X-style pagination.

        Returns:
            List of normalized Mastodon post dictionaries.
        """

        if not query or not query.strip():
            raise ValueError(
                "Mastodon search query cannot be empty."
            )

        max_results = max(
            1,
            min(
                int(max_results),
                100,
            ),
        )

        hashtags = self._expand_query_to_hashtags(
            query
        )

        if not hashtags:
            return []

        rejected = 0
        print(f"[MASTODON] hashtags={hashtags}")
        feed_buckets: Dict[
            Tuple[str, str],
            List[Dict[str, Any]],
        ] = {}

        for instance in self.instances:

            for hashtag in hashtags:

                rss_url = self._build_hashtag_url(
                    instance=instance,
                    hashtag=hashtag,
                )

                feed = self._parse_feed(
                    rss_url
                )

                entries = (
                    getattr(
                        feed,
                        "entries",
                        [],
                    )
                    or []
                )

                bucket: List[
                    Dict[str, Any]
                ] = []

                local_seen = set()

                for entry in entries:

                    normalized_post = (
                        self._normalize_entry(
                            entry=entry,
                            instance=instance,
                            hashtag=hashtag,
                            search_query=query,
                        )
                    )

                    if not normalized_post:
                        continue

                    if not self._is_recent_post(
                        normalized_post
                    ):
                        self._count("stale_rejected", host=instance)
                        continue

                    if not self._matches_query(normalized_post, query):
                        rejected += 1
                        self._count("query_rejected", host=instance)
                        continue

                    post_id = (
                        normalized_post.get(
                            "post_id"
                        )
                    )

                    if not post_id:
                        continue

                    if post_id in local_seen:
                        self._count("duplicates_removed", host=instance)
                        continue

                    local_seen.add(
                        post_id
                    )

                    bucket.append(
                        normalized_post
                    )

                    if (
                        len(bucket)
                        >= self.PER_FEED_RESULT_LIMIT
                    ):
                        break

                feed_buckets[
                    (
                        instance,
                        hashtag,
                    )
                ] = bucket

        # --------------------------------------------------
        # ROUND-ROBIN MERGE
        # --------------------------------------------------
        #
        # A productive hashtag on one server must not consume
        # the whole result budget.
        # --------------------------------------------------

        merged_posts: List[
            Dict[str, Any]
        ] = []

        seen_ids = set()

        max_bucket_size = max(
            (
                len(bucket)
                for bucket
                in feed_buckets.values()
            ),
            default=0,
        )

        ordered_keys = [
            (
                instance,
                hashtag,
            )
            for hashtag in hashtags
            for instance in self.instances
        ]

        for position in range(
            max_bucket_size
        ):

            for key in ordered_keys:

                bucket = feed_buckets.get(
                    key,
                    [],
                )

                if position >= len(bucket):
                    continue

                post = bucket[
                    position
                ]

                post_id = post.get(
                    "post_id"
                )

                if not post_id:
                    continue

                if post_id in seen_ids:
                    self._count("duplicates_removed", host=key[0])
                    continue

                seen_ids.add(
                    post_id
                )

                merged_posts.append(
                    post
                )

                if (
                    len(merged_posts)
                    >= max_results
                ):
                    print(f"[MASTODON] returned={len(merged_posts)} query_rejected={rejected}")
                    return merged_posts

        print(f"[MASTODON] returned={len(merged_posts)} query_rejected={rejected}")
        return merged_posts

    # ======================================================
    # FRESHNESS
    # ======================================================

    def _is_recent_post(
        self,
        post: Dict[str, Any],
    ) -> bool:
        """
        Rejects timestamped Mastodon posts older than the configured
        live-monitoring window.

        Missing/unparseable timestamps are retained conservatively.
        """

        published_at = post.get(
            "published_at"
        )

        if not published_at:
            return True

        try:
            published = date_parser.parse(
                str(published_at)
            )
        except (
            TypeError,
            ValueError,
            OverflowError,
        ):
            return True

        if published.tzinfo is None:
            published = published.replace(
                tzinfo=timezone.utc
            )
        else:
            published = published.astimezone(
                timezone.utc
            )

        now = datetime.now(
            timezone.utc
        )

        if published > (
            now
            + timedelta(
                minutes=10
            )
        ):
            return True

        cutoff = (
            now
            - timedelta(
                hours=self.max_post_age_hours
            )
        )

        return published >= cutoff

    # ======================================================
    # QUERY -> HASHTAGS
    # ======================================================

    def _expand_query_to_hashtags(
        self,
        query: str,
    ) -> List[str]:
        """
        Converts an X-style logical query into a compact Mastodon hashtag set.

        Mastodon RSS does not provide Reddit-style free-text search feeds,
        so topic coverage is achieved by monitoring relevant hashtags.
        """

        cleaned = self._clean_query(query)
        groups = re.findall(r"\(([^()]*)\)", cleaned)
        terms = self._extract_terms(cleaned)
        if not groups and not re.search(r"\b(?:OR|AND|NOT)\b", cleaned, re.I):
            terms = cleaned.split()
        results = []
        if len(groups) >= 2:
            # Topic feeds first, followed by migration feeds for text matching.
            terms = self._extract_terms(groups[1]) + self._extract_terms(groups[0])
        for term in terms:
            self._append_unique(results, term)
        if len(groups) < 2 and self._looks_like_general_migration_query(cleaned):
            for tag in self.MIGRATION_HASHTAGS + self.MULTILINGUAL_HASHTAGS:
                self._append_unique(results, tag)
        return results[:self.MAX_HASHTAGS]

    def _matches_query(self, post, query):
        text = unicodedata.normalize("NFKC", post.get("text", "")).casefold()
        cleaned = self._clean_query(query)
        groups = re.findall(r"\(([^()]*)\)", cleaned)
        if not groups:
            groups = [cleaned]
        for group in groups:
            terms = self._extract_terms(group)
            if not re.search(r"\b(?:OR|AND|NOT)\b", group, re.I) and not re.findall(r"\(([^()]*)\)", cleaned):
                terms = group.split()
            if terms and not any(re.search(r"(?<!\w)" + re.escape(unicodedata.normalize("NFKC", t).casefold()) + r"(?!\w)", text) for t in terms):
                return False
        return True

    def _known_hashtag_set(
        self,
    ) -> set:
        """
        Returns all currently recognized hashtag candidates.
        """

        return {
            item.lower()
            for item in (
                self.MIGRATION_HASHTAGS
                + self.TOPIC_HASHTAGS
                + self.MULTILINGUAL_HASHTAGS
            )
        }

    def _clean_query(
        self,
        query: str,
    ) -> str:
        """
        Removes X-specific operators from a logical search string.
        """

        value = str(
            query
        )

        value = re.sub(
            r"\blang:[a-zA-Z-]+\b",
            " ",
            value,
            flags=re.IGNORECASE,
        )

        value = re.sub(
            r"-is:[a-zA-Z_]+",
            " ",
            value,
            flags=re.IGNORECASE,
        )

        value = re.sub(
            r"-has:[a-zA-Z_]+",
            " ",
            value,
            flags=re.IGNORECASE,
        )

        value = re.sub(
            r"\b(?:from|to):[A-Za-z0-9_]+\b",
            " ",
            value,
            flags=re.IGNORECASE,
        )

        value = re.sub(
            r"\s+",
            " ",
            value,
        )

        return value.strip()

    def _extract_terms(
        self,
        query: str,
    ) -> List[str]:
        """
        Extracts simple words/phrases from OR-style logical queries.
        """

        value = re.sub(
            r"[()]",
            " ",
            query,
        )

        parts = re.split(
            r"\s+(?:OR|AND|NOT)\s+",
            value,
            flags=re.IGNORECASE,
        )

        results: List[str] = []

        for part in parts:

            part = (
                part.strip()
                .strip('"')
                .strip("'")
                .strip()
            )

            if not part:
                continue

            # Multi-word terms are collapsed later by _term_to_hashtag.
            if part not in results:
                results.append(
                    part
                )

        return results

    def _term_to_hashtag(
        self,
        term: str,
    ) -> Optional[str]:
        """
        Converts a simple term into a hashtag-safe token.
        """

        if not term:
            return None

        value = html.unescape(
            str(term)
        )

        value = re.sub(
            r"[^\w]+",
            "",
            value,
        )

        value = value.strip(
            "_"
        )

        if not value:
            return None

        if value.isdigit():
            return None

        return value.lower()

    def _append_unique(
        self,
        results: List[str],
        value: str,
    ) -> None:
        """
        Adds a normalized hashtag only once.
        """

        normalized = self._term_to_hashtag(
            value
        )

        if not normalized:
            return

        if normalized not in results:
            results.append(
                normalized
            )

    def _looks_like_general_migration_query(
        self,
        query: str,
    ) -> bool:
        """
        Detects broad migration-monitoring queries.
        """

        hits = sum(
            1
            for term
            in self.MIGRATION_HASHTAGS
            if re.search(
                rf"\b{re.escape(term)}\b",
                query,
                flags=re.IGNORECASE,
            )
        )

        return hits >= 2

    # ======================================================
    # FEED URL / PARSING
    # ======================================================

    def _build_hashtag_url(
        self,
        *,
        instance: str,
        hashtag: str,
    ) -> str:
        """
        Builds a Mastodon hashtag RSS URL.

        Standard Mastodon web hashtag timelines expose RSS by adding
        .rss to /tags/<hashtag>.
        """

        safe_hashtag = quote(
            hashtag.strip().lstrip("#"),
            safe="",
        )

        return (
            f"https://{instance}"
            f"/tags/{safe_hashtag}.rss"
        )

    def _parse_feed(
        self,
        url: str,
    ):
        """
        Parses one Mastodon RSS/Atom feed.
        """

        host = url.split("/")[2]
        if host in self._blocked_hosts:
            self._count('skipped_requests', host=host)
            return feedparser.parse(b"")
        if url in self._feed_cache:
            self._count('cache_hits', host=host)
            if not self._feed_health.get(url, False):
                self._count('cached_failures', host=host)
            else:
                self._count('valid_feeds', host=host)
                if not self._feed_cache[url].entries:
                    self._count('empty_feeds', host=host)
            return self._feed_cache[url]
        time.sleep(max(0, 0.5 - (time.monotonic() - self._last_request)))
        started = time.monotonic()
        self._last_request = started
        self._count('request_count', host=host)
        valid = False
        try:
            response = self._session.get(url, headers={"User-Agent": self.USER_AGENT, "Accept": "application/atom+xml,application/rss+xml,application/xml,text/xml"}, timeout=(5, 15))
            elapsed = time.monotonic() - started
            print(f"[MASTODON] HTTP {response.status_code} | {elapsed:.2f}s | {url}")
            if response.status_code >= 400:
                self._count('http_errors', host=host)
            if response.status_code == 429:
                self._count('rate_limit_errors', host=host)
                self._blocked_hosts.add(host)
            response.raise_for_status()
            feed = feedparser.parse(response.content)
            valid = bool(getattr(feed, 'version', ''))
            self._count('valid_feeds' if valid else 'invalid_feeds', host=host)
            if valid and not feed.entries:
                self._count('empty_feeds', host=host)
            print(f"[MASTODON] entries={len(feed.entries)} bozo={getattr(feed, 'bozo', False)}")
        except requests.RequestException as exc:
            if not isinstance(exc, requests.HTTPError):
                self._count('network_errors', host=host)
            print(f"[MASTODON] feed error: {type(exc).__name__}")
            feed = feedparser.parse(b"")
        finally:
            self._count('request_duration_ms', round((time.monotonic()-started)*1000), host=host)
        self._feed_cache[url] = feed
        self._feed_health[url] = valid
        return feed

    # ======================================================
    # ENTRY NORMALIZATION
    # ======================================================

    def _normalize_entry(
        self,
        *,
        entry,
        instance: str,
        hashtag: str,
        search_query: str,
    ) -> Optional[Dict[str, Any]]:
        """
        Converts one Mastodon feed entry into the monitor's normalized
        post dictionary format.
        """

        title = (
            getattr(
                entry,
                "title",
                "",
            )
            or ""
        )

        link = (
            getattr(
                entry,
                "link",
                "",
            )
            or ""
        )

        summary = (
            getattr(
                entry,
                "summary",
                "",
            )
            or getattr(
                entry,
                "description",
                "",
            )
            or getattr(
                entry,
                "content",
                "",
            )
            or ""
        )

        if isinstance(
            summary,
            list,
        ):
            summary = " ".join(
                str(
                    item.get(
                        "value",
                        "",
                    )
                    if isinstance(
                        item,
                        dict,
                    )
                    else item
                )
                for item in summary
            )

        title = self._clean_text(
            self._strip_html(
                str(title)
            )
        )

        body = self._clean_text(
            self._strip_html(
                str(summary)
            )
        )

        text = self._combine_title_and_body(
            title=title,
            body=body,
        )

        if not text:
            return None

        author = self._extract_author(
            entry
        )

        published_at = (
            self._extract_published_at(
                entry
            )
        )

        post_id = (
            self._extract_status_id(
                entry=entry,
                link=link,
            )
            or self._generate_post_id(
                link=link,
                text=text,
                published_at=published_at,
            )
        )

        language = self._extract_language(
            entry
        )

        return {
            "source":
                "MASTODON",

            "post_id":
                post_id,

            "author_id":
                author,

            "author":
                author,

            "author_name":
                author,

            "author_location":
                None,

            "author_verified":
                None,

            "text":
                text,

            "language":
                language,

            "published_at":
                published_at,

            "conversation_id":
                post_id,

            "public_metrics":
                {},

            "url":
                link or None,

            "mastodon_instance":
                instance,

            "mastodon_hashtag":
                hashtag,

            "mastodon_search_query":
                search_query,
        }

    # ======================================================
    # TEXT
    # ======================================================

    def _strip_html(
        self,
        text: str,
    ) -> str:
        """
        Removes HTML from Mastodon feed content.
        """

        if not text:
            return ""

        value = html.unescape(
            text
        )

        value = re.sub(
            r"<br\s*/?>",
            "\n",
            value,
            flags=re.IGNORECASE,
        )

        value = re.sub(
            r"</p\s*>",
            "\n",
            value,
            flags=re.IGNORECASE,
        )

        value = re.sub(
            r"<[^>]+>",
            " ",
            value,
        )

        value = re.sub(
            r"\s+",
            " ",
            value,
        )

        return value.strip()

    def _clean_text(
        self,
        text: str,
    ) -> str:
        """
        Cleans common feed formatting fragments.
        """

        if not text:
            return ""

        value = html.unescape(
            text
        )

        value = re.sub(
            r"\s+",
            " ",
            value,
        )

        return value.strip()

    def _combine_title_and_body(
        self,
        *,
        title: str,
        body: str,
    ) -> str:
        """
        Combines title and body while avoiding duplication.
        """

        title = (
            title.strip()
            if title
            else ""
        )

        body = (
            body.strip()
            if body
            else ""
        )

        if not title:
            return body

        if not body:
            return title

        if (
            title.lower()
            in body.lower()
        ):
            return body

        if (
            body.lower()
            in title.lower()
        ):
            return title

        return (
            f"{title}\n{body}"
        )

    # ======================================================
    # AUTHOR
    # ======================================================

    def _extract_author(self, entry) -> Optional[str]:
        """Extract a federated account identifier, never a display name."""
        from urllib.parse import urlsplit, unquote

        def account(value):
            value = str(value or "").strip().lstrip("@")
            if re.fullmatch(r"[A-Za-z0-9_]+@[A-Za-z0-9.-]+", value):
                return value.lower()
            return None

        def from_url(value):
            try:
                url = urlsplit(str(value or ""))
                if url.scheme not in ("http", "https") or not url.hostname:
                    return None
                path = unquote(url.path)
                match = re.fullmatch(
                    r"/@([^/]+)(?:/[0-9]+)?/?|/users/([^/]+)(?:/statuses/[0-9]+)?/?",
                    path,
                )
                if not match:
                    return None
                name = match.group(1) or match.group(2)
                return account(name if "@" in name else f"{name}@{url.hostname}")
            except ValueError:
                return None

        for field in ("id", "link"):
            result = from_url(getattr(entry, field, None))
            if result:
                return result

        detail = getattr(entry, "author_detail", None) or {}
        for field in ("href", "uri"):
            result = from_url(detail.get(field))
            if result:
                return result
        for value in (getattr(entry, "author", None), detail.get("name")):
            result = account(value)
            if result:
                return result
        return None

    # ======================================================
    # POST ID
    # ======================================================

    def _extract_status_id(
        self,
        *,
        entry,
        link: str,
    ) -> Optional[str]:
        """
        Extracts a deterministic Mastodon status identifier when possible.
        """

        entry_id = (
            getattr(
                entry,
                "id",
                None,
            )
        )

        if entry_id:
            raw = str(
                entry_id
            ).strip()

            match = re.search(
                r"(?:/@[^/]+/|/users/[^/]+/statuses/)([0-9]+)",
                raw,
                flags=re.IGNORECASE,
            )

            if match:
                return (
                    "mastodon_"
                    + match.group(
                        1
                    )
                )

        if link:

            match = re.search(
                r"(?:/@[^/]+/|/users/[^/]+/statuses/)([0-9]+)",
                link,
                flags=re.IGNORECASE,
            )

            if match:
                return (
                    "mastodon_"
                    + match.group(
                        1
                    )
                )

        return None

    def _generate_post_id(
        self,
        *,
        link: str,
        text: str,
        published_at: Optional[str],
    ) -> str:
        """
        Generates deterministic fallback ID.
        """

        seed = (
            f"{link}|"
            f"{text}|"
            f"{published_at}"
        )

        digest = (
            hashlib.sha256(
                seed.encode(
                    "utf-8"
                )
            )
            .hexdigest()[:20]
        )

        return (
            f"mastodon_{digest}"
        )

    # ======================================================
    # LANGUAGE
    # ======================================================

    def _extract_language(
        self,
        entry,
    ) -> Optional[str]:
        """
        Extracts language metadata when the feed provides it.
        """

        for field in (
            "language",
            "lang",
        ):

            value = getattr(
                entry,
                field,
                None,
            )

            if value:
                return str(
                    value
                ).strip()

        return None

    # ======================================================
    # PUBLICATION TIME
    # ======================================================

    def _extract_published_at(
        self,
        entry,
    ) -> Optional[str]:
        """
        Converts feed publication time to UTC ISO-8601.
        """

        for parsed_field in (
            "published_parsed",
            "updated_parsed",
        ):

            parsed = getattr(
                entry,
                parsed_field,
                None,
            )

            if not parsed:
                continue

            try:
                dt = datetime(
                    *parsed[:6],
                    tzinfo=timezone.utc,
                )

                return (
                    dt.isoformat()
                    .replace(
                        "+00:00",
                        "Z",
                    )
                )

            except (
                TypeError,
                ValueError,
            ):
                pass

        raw_date = (
            getattr(
                entry,
                "published",
                None,
            )
            or getattr(
                entry,
                "updated",
                None,
            )
        )

        if raw_date:
            return str(
                raw_date
            )

        return None


# ==========================================================
# MANUAL TEST
# ==========================================================

if __name__ == "__main__":

    collector = (
        MastodonCollector()
    )

    test_queries = [
        (
            "(migration OR migrant OR migrants OR "
            "refugee OR refugees OR asylum)"
        ),
        (
            "(migrant OR migrants OR refugee OR refugees) "
            "(border OR crossing OR route OR checkpoint OR patrol)"
        ),
        (
            "(migrant OR migrants OR refugee OR refugees) "
            "(boat OR vessel OR sea OR rescue)"
        ),
        (
            "(migrant OR migrants OR migration) "
            "(smuggler OR smuggling OR trafficking OR transport)"
        ),
    ]

    print(
        "==================================="
    )

    print(
        "Mastodon Collector Test"
    )

    print(
        "==================================="
    )

    print(
        "Instances:",
        collector.instances,
    )

    for query in test_queries:

        print()

        print(
            "Query:"
        )

        print(
            query
        )

        hashtags = (
            collector._expand_query_to_hashtags(
                query
            )
        )

        print(
            "Hashtags:"
        )

        for item in hashtags:

            print(
                " -",
                item,
            )

        posts = (
            collector.search_recent(
                query=query,
                max_results=20,
                max_pages=1,
            )
        )

        print(
            "Posts collected:",
            len(posts),
        )

        for post in posts[:5]:

            print(
                "-----------------------------------"
            )

            print(
                "Source:",
                post.get(
                    "source"
                ),
            )

            print(
                "Instance:",
                post.get(
                    "mastodon_instance"
                ),
            )

            print(
                "Hashtag:",
                post.get(
                    "mastodon_hashtag"
                ),
            )

            print(
                "Author:",
                post.get(
                    "author"
                ),
            )

            print(
                "Published:",
                post.get(
                    "published_at"
                ),
            )

            print(
                "Text:",
                post.get(
                    "text"
                ),
            )

            print(
                "URL:",
                post.get(
                    "url"
                ),
            )
