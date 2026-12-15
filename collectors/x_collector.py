"""
Migration OSINT Monitor

File:
x_collector.py

Version:
2.2.0

Description:
X API collector for recent and historical migration-related posts.

Features:
- Recent search
- Full archive search
- Pagination
- Author metadata
- Public engagement metrics
- Reply, quote and repost identification
- Long-form post support
- Technical migration detection
- Request diagnostics
- Rate limit monitoring
- Controlled retry handling
- Duplicate prevention
- Backward-compatible output
"""

import re
import time
import unicodedata

from datetime import datetime, timezone
from typing import Dict, List, Optional, Any, Set

import requests

from config import X_BEARER_TOKEN


class XCollector:
    """
    Handles communication with the X API v2.
    """

    VERSION = "2.2.0"

    BASE_URL = "https://api.x.com/2"

    RECENT_SEARCH_ENDPOINT = "/tweets/search/recent"
    FULL_ARCHIVE_ENDPOINT = "/tweets/search/all"

    REQUEST_TIMEOUT = 30
    CONNECT_TIMEOUT = 5

    MAX_RETRIES = 2
    MAX_RETRY_WAIT = 15

    MIN_RESULTS = 10
    MAX_RECENT_RESULTS = 100
    MAX_ARCHIVE_RESULTS = 500

    BASIC_TWEET_FIELDS = (
        "id,text,author_id,created_at,lang,"
        "conversation_id,public_metrics"
    )

    EXTENDED_TWEET_FIELDS = (
        "id,text,author_id,created_at,lang,"
        "conversation_id,public_metrics,"
        "referenced_tweets,in_reply_to_user_id,"
        "entities,note_tweet"
    )

    BASIC_USER_FIELDS = (
        "id,name,username,location,verified"
    )

    EXTENDED_USER_FIELDS = (
        "id,name,username,location,verified,"
        "created_at,public_metrics"
    )

    TECHNICAL_MIGRATION_TERMS = (
        "database migration",
        "data migration",
        "cloud migration",
        "server migration",
        "software migration",
        "system migration",
        "schema migration",
        "token migration",
        "wallet migration",
        "platform migration",
        "website migration",
        "account migration",
        "instance migration",
        "migration script",
        "migration tool",
        "migration guide",
        "migration to mastodon",
        "migration to bluesky",
        "database schema",
        "migrate database",
        "migrate server",
        "migrate to cloud",
        "migrate to another instance",
        "wordpress migration",
        "sql migration",
        "kubernetes migration",
        "api migration",
        "blockchain migration",
        "migration de données",
        "migración de datos",
        "migración de servidores",
        "миграция данных",
        "миграция базы данных",
        "adatmigráció",
        "adatbázis-migráció",
        "szervermigráció",
    )

    HUMAN_MIGRATION_TERMS = (
        "migrant",
        "migrants",
        "refugee",
        "refugees",
        "asylum seeker",
        "asylum seekers",
        "immigrant",
        "immigrants",
        "immigration",
        "border crossing",
        "human smuggling",
        "people smuggling",
        "deportation",
        "displaced people",
        "forced displacement",
        "migrantes",
        "inmigrantes",
        "refugiados",
        "réfugiés",
        "demandeurs d'asile",
        "migranti",
        "rifugiati",
        "мигрант",
        "беженец",
        "göçmen",
        "mülteci",
        "مهاجر",
        "لاجئ",
        "پناهنده",
        "مهاجرت",
        "menekült",
        "bevándorló",
        "migráns",
    )

    def __init__(self):
        """
        Initializes the collector and HTTP session.
        """

        if not X_BEARER_TOKEN:
            raise ValueError(
                "X_BEARER_TOKEN is not configured. "
                "Add it to the environment or "
                "GitHub Actions secrets."
            )

        self.headers = {
            "Authorization": f"Bearer {X_BEARER_TOKEN}",
            "User-Agent": (
                f"MigrationOSINTMonitor/{self.VERSION}"
            ),
            "Accept": "application/json",
        }

        self.session = requests.Session()
        self.session.headers.update(self.headers)

        self.extended_fields_enabled = True

        self.rate_limit_remaining = None
        self.rate_limit_reset = None

        self.blocked_until = None
        self.authentication_failed = False

        self._last_health = {}
        self.statistics = {
            "requests": 0,
            "http_errors": 0,
            "network_errors": 0,
            "request_duration_ms": 0,
            "successful_requests": 0,
            "failed_requests": 0,
            "retries": 0,
            "rate_limit_errors": 0,
            "field_fallbacks": 0,
            "pages_received": 0,
            "posts_received": 0,
            "posts_returned": 0,
            "duplicates_removed": 0,
            "technical_migration_candidates": 0,
            "replies": 0,
            "quotes": 0,
            "reposts": 0,
            "long_form_posts": 0,
            "partial_api_errors": 0,
        }

        print(
            f"[X] Collector v{self.VERSION} initialized."
        )

    def is_configured(self) -> bool:
        """
        Returns True if an X Bearer Token is configured.
        """

        return bool(X_BEARER_TOKEN)

    def get_statistics(self) -> Dict[str, Any]:
        """
        Returns cumulative collector statistics.
        """

        return {
            **self.statistics,
            "version": self.VERSION,
            "extended_fields_enabled": (
                self.extended_fields_enabled
            ),
            "rate_limit_remaining": (
                self.rate_limit_remaining
            ),
            "rate_limit_reset": self.rate_limit_reset,
        }

    def reset_statistics(self) -> None:
        """
        Resets counters without resetting API restrictions.
        """

        for key in self.statistics:
            self.statistics[key] = 0

    def close(self) -> None:
        """
        Closes the persistent HTTP session.
        """

        self.session.close()

    def search_recent(
        self,
        query: str,
        max_results: int = 100,
        max_pages: Optional[int] = None,
    ) -> List[Dict[str, Any]]:
        """
        Searches public X posts from the recent-search window.

        max_results:
            Number of posts requested per API page.

        max_pages:
            Maximum number of pages.
            None preserves unrestricted pagination.
        """

        return self._search(
            endpoint=self.RECENT_SEARCH_ENDPOINT,
            query=query,
            max_results=max_results,
            max_pages=max_pages,
        )

    def search_archive(
        self,
        query: str,
        start_time: datetime,
        end_time: datetime,
        max_results: int = 100,
        max_pages: Optional[int] = None,
    ) -> List[Dict[str, Any]]:
        """
        Searches the X full archive.

        Requires an API access level supporting archive search.
        """

        start_time = self._ensure_utc(start_time)
        end_time = self._ensure_utc(end_time)

        if start_time >= end_time:
            raise ValueError(
                "start_time must be earlier than end_time."
            )

        return self._search(
            endpoint=self.FULL_ARCHIVE_ENDPOINT,
            query=query,
            start_time=start_time,
            end_time=end_time,
            max_results=max_results,
            max_pages=max_pages,
        )

    def get_health_diagnostics(self) -> Dict[str, Any]:
        """Return aggregate measurements for the most recent search only."""
        return dict(self._last_health)

    def _search(self, *args, **kwargs):
        before = dict(self.statistics)
        started = time.monotonic()
        self._last_health = {}
        failed = False
        try:
            return self._search_impl(*args, **kwargs)
        except Exception:
            failed = True
            raise
        finally:
            delta = {k: v - before[k] for k, v in self.statistics.items()}
            self._last_health = {
                "request_count": delta["requests"],
                "http_errors": delta["http_errors"],
                "rate_limit_errors": delta["rate_limit_errors"],
                "cache_hits": 0,
                "network_errors": delta["network_errors"],
                "request_duration_ms": delta["request_duration_ms"],
                "duration_seconds": round(time.monotonic() - started, 3),
                "rate_limit_remaining": self.rate_limit_remaining,
                "collector_version": self.VERSION,
                "failed": failed,
                "partial_api_errors": delta["partial_api_errors"],
                "pages_received": delta["pages_received"],
                "retries": delta["retries"],
            }

    def _search_impl(
        self,
        endpoint: str,
        query: str,
        max_results: int,
        max_pages: Optional[int],
        start_time: Optional[datetime] = None,
        end_time: Optional[datetime] = None,
    ) -> List[Dict[str, Any]]:
        """
        Internal search method with pagination,
        duplicate prevention and API diagnostics.
        """

        if not query or not query.strip():
            raise ValueError(
                "Search query cannot be empty."
            )

        query = query.strip()

        if max_pages is not None:
            max_pages = int(max_pages)

            if max_pages < 1:
                return []

        max_results = self._validate_result_limit(
            endpoint=endpoint,
            max_results=max_results,
        )

        self._check_api_availability()

        url = f"{self.BASE_URL}{endpoint}"

        params = self._build_search_params(
            query=query,
            max_results=max_results,
            start_time=start_time,
            end_time=end_time,
        )

        all_posts: List[Dict[str, Any]] = []

        seen_post_ids: Set[str] = set()
        seen_page_tokens: Set[str] = set()

        next_token: Optional[str] = None
        page_number = 0

        duplicates = 0
        technical_candidates = 0
        replies = 0
        quotes = 0
        reposts = 0
        long_form_posts = 0

        print(
            f"[X] Search started | "
            f"endpoint={endpoint} | "
            f"limit={max_results} | "
            f"pages={max_pages}"
        )

        print(f"[X] Query: {query}")

        while True:

            if (
                max_pages is not None
                and page_number >= max_pages
            ):
                break

            request_params = params.copy()

            if not self.extended_fields_enabled:
                request_params["tweet.fields"] = (
                    self.BASIC_TWEET_FIELDS
                )
                request_params["user.fields"] = (
                    self.BASIC_USER_FIELDS
                )

            if next_token:
                request_params["next_token"] = next_token

            response = self._request(
                url=url,
                params=request_params,
            )

            # If an extended field is unsupported,
            # retry using the original basic fields.

            if (
                response.status_code == 400
                and self.extended_fields_enabled
                and self._is_field_error(response)
            ):
                self.extended_fields_enabled = False

                self.statistics["field_fallbacks"] += 1

                print(
                    "[X] Extended fields rejected. "
                    "Retrying with basic API fields."
                )

                request_params["tweet.fields"] = (
                    self.BASIC_TWEET_FIELDS
                )

                request_params["user.fields"] = (
                    self.BASIC_USER_FIELDS
                )

                response = self._request(
                    url=url,
                    params=request_params,
                )

            self._raise_for_api_error(response)

            try:
                payload = response.json()
            except ValueError as exc:
                raise RuntimeError(
                    "X API returned invalid JSON."
                ) from exc

            if not isinstance(payload, dict):
                raise RuntimeError(
                    "Unexpected X API response format."
                )

            api_errors = payload.get("errors") or []

            if api_errors:
                self.statistics["partial_api_errors"] += (
                    len(api_errors)
                )

                print(
                    f"[X] API response contains "
                    f"{len(api_errors)} error(s)."
                )

                if not payload.get("data"):
                    raise RuntimeError(
                        f"X API returned errors without "
                        f"post data: {str(api_errors)[:500]}"
                    )

            users = self._build_user_lookup(payload)

            posts = payload.get("data") or []

            self.statistics["pages_received"] += 1
            self.statistics["posts_received"] += len(posts)

            page_number += 1

            print(
                f"[X] Page {page_number} | "
                f"posts={len(posts)} | "
                f"authors={len(users)}"
            )

            for post in posts:

                if not isinstance(post, dict):
                    continue

                post_id = post.get("id")

                if not post_id:
                    continue

                post_id = str(post_id)

                if post_id in seen_post_ids:
                    duplicates += 1
                    continue

                seen_post_ids.add(post_id)

                normalized_post = self._normalize_post(
                    post=post,
                    users=users,
                )

                if normalized_post.get(
                    "possible_technical_migration"
                ):
                    technical_candidates += 1

                if normalized_post.get("is_reply"):
                    replies += 1

                if normalized_post.get("is_quote"):
                    quotes += 1

                if normalized_post.get("is_repost"):
                    reposts += 1

                if normalized_post.get("is_long_form"):
                    long_form_posts += 1

                all_posts.append(normalized_post)

            meta = payload.get("meta") or {}

            next_token = meta.get("next_token")

            if not next_token:
                break

            if next_token in seen_page_tokens:
                print(
                    "[X] Repeated pagination token. "
                    "Pagination stopped."
                )
                break

            seen_page_tokens.add(next_token)

            if self.rate_limit_remaining == 0:
                print(
                    "[X] API quota exhausted. "
                    "Returning collected pages."
                )
                break

        self.statistics["posts_returned"] += len(
            all_posts
        )

        self.statistics["duplicates_removed"] += duplicates

        self.statistics[
            "technical_migration_candidates"
        ] += technical_candidates

        self.statistics["replies"] += replies
        self.statistics["quotes"] += quotes
        self.statistics["reposts"] += reposts
        self.statistics["long_form_posts"] += long_form_posts

        print(
            f"[X] SEARCH SUMMARY | "
            f"pages={page_number} | "
            f"returned={len(all_posts)} | "
            f"duplicates={duplicates} | "
            f"technical_migration={technical_candidates} | "
            f"replies={replies} | "
            f"quotes={quotes} | "
            f"reposts={reposts} | "
            f"long_form={long_form_posts}"
        )

        return all_posts

    def _build_search_params(
        self,
        query: str,
        max_results: int,
        start_time: Optional[datetime] = None,
        end_time: Optional[datetime] = None,
    ) -> Dict[str, Any]:
        """
        Builds API request parameters.
        """

        params: Dict[str, Any] = {
            "query": query,
            "max_results": max_results,
            "expansions": "author_id",
            "tweet.fields": (
                self.EXTENDED_TWEET_FIELDS
                if self.extended_fields_enabled
                else self.BASIC_TWEET_FIELDS
            ),
            "user.fields": (
                self.EXTENDED_USER_FIELDS
                if self.extended_fields_enabled
                else self.BASIC_USER_FIELDS
            ),
        }

        if start_time is not None:
            params["start_time"] = self._to_x_timestamp(
                start_time
            )

        if end_time is not None:
            params["end_time"] = self._to_x_timestamp(
                end_time
            )

        return params

    def _validate_result_limit(
        self,
        endpoint: str,
        max_results: int,
    ) -> int:
        """
        Applies endpoint-specific result limits.
        """

        try:
            max_results = int(max_results)
        except (ValueError, TypeError):
            max_results = 100

        upper_limit = (
            self.MAX_ARCHIVE_RESULTS
            if endpoint == self.FULL_ARCHIVE_ENDPOINT
            else self.MAX_RECENT_RESULTS
        )

        return max(
            self.MIN_RESULTS,
            min(max_results, upper_limit),
        )

    def _request(
        self,
        url: str,
        params: Dict[str, Any],
    ) -> requests.Response:
        """
        Executes an API request.

        Retries temporary network failures and selected
        server-side errors.

        Authentication and rate-limit errors are not
        repeatedly retried.
        """

        last_exception = None

        for attempt in range(self.MAX_RETRIES + 1):

            self._check_api_availability()

            started = time.monotonic()

            self.statistics["requests"] += 1

            try:
                response = self.session.get(
                    url,
                    params=params,
                    timeout=(
                        self.CONNECT_TIMEOUT,
                        self.REQUEST_TIMEOUT,
                    ),
                )

            except (
                requests.exceptions.Timeout,
                requests.exceptions.ConnectionError,
            ) as exc:

                last_exception = exc
                self.statistics["network_errors"] += 1
                self.statistics["request_duration_ms"] += round((time.monotonic() - started) * 1000)

                self.statistics["failed_requests"] += 1

                print(
                    f"[X] Network error | "
                    f"attempt={attempt + 1} | "
                    f"type={type(exc).__name__}"
                )

                if attempt >= self.MAX_RETRIES:
                    break

                self.statistics["retries"] += 1

                time.sleep(
                    min(
                        2 ** (attempt + 1),
                        self.MAX_RETRY_WAIT,
                    )
                )

                continue

            elapsed = time.monotonic() - started
            self.statistics["request_duration_ms"] += round(elapsed * 1000)

            self._update_rate_limits(response)

            print(
                f"[X] HTTP {response.status_code} | "
                f"{elapsed:.2f}s | "
                f"remaining={self.rate_limit_remaining}"
            )

            if response.ok:

                self.statistics[
                    "successful_requests"
                ] += 1

                return response

            self.statistics["failed_requests"] += 1
            self.statistics["http_errors"] += 1

            if response.status_code == 429:

                self.statistics["rate_limit_errors"] += 1

                self._register_rate_limit(response)

                return response

            if response.status_code == 401:

                self.authentication_failed = True

                return response

            if (
                response.status_code
                in (500, 502, 503, 504)
                and attempt < self.MAX_RETRIES
            ):

                self.statistics["retries"] += 1

                retry_wait = min(
                    2 ** (attempt + 1),
                    self.MAX_RETRY_WAIT,
                )

                retry_after = response.headers.get(
                    "Retry-After"
                )

                if retry_after:
                    try:
                        requested_wait = float(retry_after)

                        if (
                            requested_wait
                            > self.MAX_RETRY_WAIT
                        ):
                            return response

                        retry_wait = max(
                            retry_wait,
                            requested_wait,
                        )

                    except ValueError:
                        pass

                print(
                    f"[X] Temporary server error. "
                    f"Retry in {retry_wait}s."
                )

                time.sleep(retry_wait)

                continue

            return response

        raise RuntimeError(
            "X API network request failed after "
            f"{self.MAX_RETRIES + 1} attempts."
        ) from last_exception

    def _normalize_post(
        self,
        post: Dict[str, Any],
        users: Dict[str, Dict[str, Any]],
    ) -> Dict[str, Any]:
        """
        Converts an X API post into the internal format.

        All original fields are preserved.
        Additional fields are optional.
        """

        author_id = post.get("author_id")

        if author_id is not None:
            author_id = str(author_id)

        author_data = users.get(
            author_id,
            {},
        )

        username = author_data.get("username")

        post_id = post.get("id")

        if post_id is not None:
            post_id = str(post_id)

        if username and post_id:

            url = (
                f"https://x.com/{username}/status/{post_id}"
            )

        elif post_id:

            url = f"https://x.com/i/web/status/{post_id}"

        else:

            url = None

        note_tweet = post.get("note_tweet") or {}

        original_text = post.get("text") or ""

        long_text = note_tweet.get("text")

        text = long_text or original_text

        references = self._normalize_references(
            post.get("referenced_tweets") or []
        )

        reply_ids = [
            item["id"]
            for item in references
            if item["type"] == "replied_to"
        ]

        quote_ids = [
            item["id"]
            for item in references
            if item["type"] == "quoted"
        ]

        repost_ids = [
            item["id"]
            for item in references
            if item["type"] == "retweeted"
        ]

        is_reply = bool(
            reply_ids
            or post.get("in_reply_to_user_id")
        )

        is_quote = bool(quote_ids)

        is_repost = bool(repost_ids)

        if is_repost:
            post_type = "REPOST"
        elif is_quote and is_reply:
            post_type = "QUOTE_REPLY"
        elif is_quote:
            post_type = "QUOTE"
        elif is_reply:
            post_type = "REPLY"
        elif self.extended_fields_enabled:
            post_type = "ORIGINAL"
        else:
            post_type = "UNKNOWN"

        author_metrics = (
            author_data.get("public_metrics") or {}
        )

        public_metrics = post.get("public_metrics") or {}

        author_created_at = author_data.get("created_at")

        author_account_age_days = (
            self._calculate_account_age(
                author_created_at=author_created_at,
                post_created_at=post.get("created_at"),
            )
        )

        technical_matches = (
            self._detect_technical_migration(text)
        )

        human_migration_matches = self._find_terms(
            text=text,
            terms=self.HUMAN_MIGRATION_TERMS,
        )

        possible_technical_migration = bool(
            technical_matches
            and not human_migration_matches
        )

        entities = (
            note_tweet.get("entities")
            or post.get("entities")
            or {}
        )

        hashtags = self._extract_hashtags(entities)

        mentions = self._extract_mentions(entities)

        source_urls = self._extract_urls(entities)

        return {

            # -----------------------------------
            # ORIGINAL BACKWARD-COMPATIBLE FIELDS
            # -----------------------------------

            "source": "X",

            "post_id": post_id,

            "author_id": author_id,

            "author": username,

            "author_name": author_data.get("name"),

            "author_location": author_data.get("location"),

            "author_verified": author_data.get("verified"),

            "text": text,

            "language": post.get("lang"),

            "published_at": post.get("created_at"),

            "conversation_id": post.get("conversation_id"),

            "public_metrics": public_metrics,

            "url": url,

            # -----------------------------------
            # AUTHOR METADATA
            # -----------------------------------

            "author_created_at": author_created_at,

            "author_account_age_days": (
                author_account_age_days
            ),

            "author_public_metrics": author_metrics,

            "author_followers_count": (
                author_metrics.get("followers_count")
            ),

            "author_following_count": (
                author_metrics.get("following_count")
            ),

            "author_tweet_count": (
                author_metrics.get("tweet_count")
            ),

            "author_listed_count": (
                author_metrics.get("listed_count")
            ),

            # -----------------------------------
            # POST RELATIONSHIPS
            # -----------------------------------

            "post_type": post_type,

            "referenced_tweets": references,

            "is_reply": is_reply,

            "is_quote": is_quote,

            "is_repost": is_repost,

            "reply_to_post_ids": reply_ids,

            "quoted_post_ids": quote_ids,

            "reposted_post_ids": repost_ids,

            "in_reply_to_user_id": (
                post.get("in_reply_to_user_id")
            ),

            # -----------------------------------
            # TEXT AND PUBLIC ENTITIES
            # -----------------------------------

            "original_text": original_text,

            "is_long_form": bool(long_text),

            "hashtags": hashtags,

            "mentions": mentions,

            "source_urls": source_urls,

            # -----------------------------------
            # CONTENT QUALITY SIGNALS
            # -----------------------------------

            "possible_technical_migration": (
                possible_technical_migration
            ),

            "technical_migration_matches": (
                technical_matches
            ),

            "human_migration_matches": (
                human_migration_matches
            ),

            # -----------------------------------
            # COLLECTOR METADATA
            # -----------------------------------

            "collector_version": self.VERSION,

            "extended_metadata_available": (
                self.extended_fields_enabled
            ),

            "collected_at": (
                datetime.now(timezone.utc).isoformat()
            ),
        }

    def _normalize_references(
        self,
        references: List[Dict[str, Any]],
    ) -> List[Dict[str, str]]:
        """
        Normalizes public post references.
        """

        result = []
        seen = set()

        for reference in references:

            if not isinstance(reference, dict):
                continue

            reference_id = reference.get("id")
            reference_type = reference.get("type")

            if not reference_id or not reference_type:
                continue

            key = (
                str(reference_id),
                str(reference_type),
            )

            if key in seen:
                continue

            seen.add(key)

            result.append({
                "id": str(reference_id),
                "type": str(reference_type),
            })

        return result

    def _extract_hashtags(
        self,
        entities: Dict[str, Any],
    ) -> List[str]:
        """
        Extracts hashtags from public post entities.
        """

        result = []

        for item in entities.get("hashtags") or []:

            tag = item.get("tag")

            if tag and tag not in result:
                result.append(tag)

        return result

    def _extract_mentions(
        self,
        entities: Dict[str, Any],
    ) -> List[str]:
        """
        Extracts publicly visible account mentions.
        """

        result = []

        for item in entities.get("mentions") or []:

            username = item.get("username")

            if username and username not in result:
                result.append(username)

        return result

    def _extract_urls(
        self,
        entities: Dict[str, Any],
    ) -> List[str]:
        """
        Extracts public URLs without fetching them.
        """

        result = []

        for item in entities.get("urls") or []:

            url = (
                item.get("unwound_url")
                or item.get("expanded_url")
                or item.get("url")
            )

            if url and url not in result:
                result.append(url)

        return result

    def _normalize_text(
        self,
        text: str,
    ) -> str:
        """
        Normalizes Unicode and whitespace for matching.
        """

        if not text:
            return ""

        text = unicodedata.normalize(
            "NFKC",
            str(text),
        )

        text = text.casefold()

        text = text.replace("’", "'")

        text = text.replace("\u200c", " ")

        text = text.replace("\u200d", "")

        text = re.sub(r"\s+", " ", text)

        return text.strip()

    def _find_terms(
        self,
        text: str,
        terms,
    ) -> List[str]:
        """
        Returns matching terms.

        Word boundaries are used for Latin-script terms.
        Other scripts use normalized substring matching.
        """

        normalized_text = self._normalize_text(text)

        matches = []

        for term in terms:

            normalized_term = self._normalize_text(term)

            if not normalized_term:
                continue

            if re.fullmatch(
                r"[a-z0-9\s'\-]+",
                normalized_term,
            ):

                pattern = (
                    r"(?<!\w)"
                    + re.escape(normalized_term)
                    + r"(?!\w)"
                )

                matched = bool(
                    re.search(
                        pattern,
                        normalized_text,
                    )
                )

            else:

                matched = (
                    normalized_term in normalized_text
                )

            if matched and term not in matches:
                matches.append(term)

        return matches

    def _detect_technical_migration(
        self,
        text: str,
    ) -> List[str]:
        """
        Detects potential IT-related migration content.

        This is a quality signal, not a deletion rule.
        """

        return self._find_terms(
            text=text,
            terms=self.TECHNICAL_MIGRATION_TERMS,
        )

    def _calculate_account_age(
        self,
        author_created_at: Optional[str],
        post_created_at: Optional[str] = None,
    ) -> Optional[int]:
        """
        Calculates account age at post publication time.

        Missing or invalid timestamps return None.
        """

        if not author_created_at:
            return None

        try:
            created_at = datetime.fromisoformat(
                author_created_at.replace(
                    "Z",
                    "+00:00",
                )
            )

            created_at = self._ensure_utc(created_at)

            if post_created_at:

                reference_time = datetime.fromisoformat(
                    post_created_at.replace(
                        "Z",
                        "+00:00",
                    )
                )

                reference_time = self._ensure_utc(
                    reference_time
                )

            else:

                reference_time = datetime.now(
                    timezone.utc
                )

            age = (
                reference_time - created_at
            ).days

            if age < 0:
                return None

            return age

        except (ValueError, TypeError, AttributeError):
            return None

    def _build_user_lookup(
        self,
        payload: Dict[str, Any],
    ) -> Dict[str, Dict[str, Any]]:
        """
        Builds an author lookup table from API includes.
        """

        includes = payload.get("includes") or {}

        users = includes.get("users") or []

        return {
            str(user["id"]): user
            for user in users
            if isinstance(user, dict)
            and user.get("id")
        }

    def _ensure_utc(
        self,
        value: datetime,
    ) -> datetime:
        """
        Converts a datetime to timezone-aware UTC.
        """

        if not isinstance(value, datetime):
            raise TypeError(
                "Expected a datetime object."
            )

        if value.tzinfo is None:

            return value.replace(
                tzinfo=timezone.utc
            )

        return value.astimezone(
            timezone.utc
        )

    def _to_x_timestamp(
        self,
        value: datetime,
    ) -> str:
        """
        Converts a datetime to RFC3339 UTC format.
        """

        value = self._ensure_utc(value)

        return value.strftime(
            "%Y-%m-%dT%H:%M:%SZ"
        )

    def _update_rate_limits(
        self,
        response: requests.Response,
    ) -> None:
        """
        Reads rate-limit information from API headers.
        """

        remaining = response.headers.get(
            "x-rate-limit-remaining"
        )

        reset = response.headers.get(
            "x-rate-limit-reset"
        )

        try:
            self.rate_limit_remaining = (
                int(remaining)
                if remaining is not None
                else None
            )

        except (ValueError, TypeError):

            self.rate_limit_remaining = None

        try:
            self.rate_limit_reset = (
                int(reset)
                if reset is not None
                else None
            )

        except (ValueError, TypeError):

            self.rate_limit_reset = None

    def _register_rate_limit(
        self,
        response: requests.Response,
    ) -> None:
        """
        Temporarily blocks further requests after HTTP 429.

        No long automatic waits are performed.
        """

        now = time.time()

        reset_time = self.rate_limit_reset

        retry_after = response.headers.get(
            "Retry-After"
        )

        if retry_after:

            try:
                retry_time = now + max(
                    0,
                    float(retry_after),
                )

                reset_time = max(
                    reset_time or 0,
                    retry_time,
                )

            except (ValueError, TypeError):
                pass

        if reset_time and reset_time > now:

            self.blocked_until = reset_time

        else:

            # Conservative fallback if no reset time
            # is supplied by the API.

            self.blocked_until = now + 900

        reset_datetime = datetime.fromtimestamp(
            self.blocked_until,
            tz=timezone.utc,
        )

        print(
            "[X] Rate limit reached. "
            f"Requests paused until "
            f"{reset_datetime.isoformat()}"
        )

    def _check_api_availability(self) -> None:
        """
        Prevents repeated requests during known restrictions.
        """

        if self.authentication_failed:

            raise RuntimeError(
                "X API authentication previously failed. "
                "Check X_BEARER_TOKEN."
            )

        now = time.time()

        if (
            self.blocked_until
            and now < self.blocked_until
        ):

            raise RuntimeError(
                "X API temporarily unavailable "
                "because of a previous rate-limit error."
            )

        if (
            self.blocked_until
            and now >= self.blocked_until
        ):

            self.blocked_until = None

        if (
            self.rate_limit_remaining == 0
            and self.rate_limit_reset
            and now < self.rate_limit_reset
        ):

            raise RuntimeError(
                "X API rate-limit quota exhausted."
            )

    def _is_field_error(
        self,
        response: requests.Response,
    ) -> bool:
        """
        Detects errors related to optional API fields.
        """

        try:
            payload = response.json()
        except ValueError:
            payload = {}

        error_text = (
            str(payload) + " " + response.text
        ).casefold()

        return any(
            term in error_text
            for term in (
                "tweet.fields",
                "user.fields",
                "note_tweet",
                "referenced_tweets",
                "in_reply_to_user_id",
            )
        )

    def _raise_for_api_error(
        self,
        response: requests.Response,
    ) -> None:
        """
        Converts common X API errors into readable exceptions.
        """

        if response.ok:
            return

        try:
            payload = response.json()
        except ValueError:
            payload = {}

        if not isinstance(payload, dict):
            payload = {}

        detail = (
            payload.get("detail")
            or payload.get("title")
            or payload.get("errors")
            or response.text
        )

        detail = str(detail)[:1000]

        status_code = response.status_code

        if status_code == 400:

            raise RuntimeError(
                "X API rejected the request "
                f"(HTTP 400): {detail}"
            )

        if status_code == 401:

            raise RuntimeError(
                "X API authentication failed. "
                "Check X_BEARER_TOKEN."
            )

        if status_code == 402:

            raise RuntimeError(
                "X API returned HTTP 402. "
                "Check available API credits "
                f"and billing settings: {detail}"
            )

        if status_code == 403:

            raise RuntimeError(
                "X API returned HTTP 403. "
                "The current API project may not "
                "have permission to use this endpoint "
                f"or requested fields: {detail}"
            )

        if status_code == 404:

            raise RuntimeError(
                "X API endpoint or resource not found "
                f"(HTTP 404): {detail}"
            )

        if status_code == 429:

            raise RuntimeError(
                "X API rate limit reached. "
                "Further requests are temporarily paused. "
                f"Reset timestamp: {self.rate_limit_reset}"
            )

        if status_code >= 500:

            raise RuntimeError(
                "X API server error "
                f"(HTTP {status_code}): {detail}"
            )

        raise RuntimeError(
            "X API request failed "
            f"(HTTP {status_code}): {detail}"
        )
