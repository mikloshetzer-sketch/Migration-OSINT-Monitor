
"""
Migration OSINT Monitor

File:
analysis/query_engine.py

Version: 2.0

Central query configuration engine.
Supports global, regional, multilingual and
platform-specific monitoring configurations.
"""

import json
from pathlib import Path
from typing import Dict, List, Optional


class QueryEngine:

    SUPPORTED_PLATFORMS = (
        "X",
        "REDDIT",
        "MASTODON",
        "TELEGRAM",
    )

    DEFAULT_LIMITS = {
        "X": 10,
        "REDDIT": 10,
        "MASTODON": 10,
        "TELEGRAM": 10,
    }

    DEFAULT_MAX_PAGES = 1

    def __init__(
        self,
        query_directory: str = "config/queries",
    ):
        self.query_directory = Path(query_directory)

    # ==================================================
    # LOAD QUERY CONFIGURATIONS
    # ==================================================

    def load_queries(self) -> List[Dict]:

        query_list = []
        seen_ids = set()

        if not self.query_directory.exists():
            print(
                "QUERY ENGINE WARNING: "
                "Query directory not found."
            )
            return query_list

        for file in sorted(
            self.query_directory.glob("*.json")
        ):

            try:
                with open(
                    file,
                    "r",
                    encoding="utf-8",
                ) as f:
                    config = json.load(f)

            except (OSError, ValueError) as error:
                raise ValueError(
                    f"Invalid query configuration: "
                    f"{file.name}: {error}"
                ) from error

            if not isinstance(config, dict):
                raise ValueError(
                    f"Invalid configuration object: "
                    f"{file.name}"
                )

            if not config.get("enabled", False):
                continue

            query_group = config.get(
                "name",
                file.stem,
            )

            queries = config.get("queries", [])

            if not isinstance(queries, list):
                raise ValueError(
                    f"Invalid query list: {file.name}"
                )

            for definition in queries:

                if not isinstance(definition, dict):
                    raise ValueError(
                        f"Invalid query definition: "
                        f"{file.name}"
                    )

                if not definition.get("enabled", True):
                    continue

                query = dict(definition)

                query_id = str(
                    query.get("id") or ""
                ).strip()

                query_text = str(
                    query.get("query") or ""
                ).strip()

                if not query_id or not query_text:
                    raise ValueError(
                        f"Missing query ID or text: "
                        f"{file.name}"
                    )

                if query_id in seen_ids:
                    raise ValueError(
                        f"Duplicate query ID: {query_id}"
                    )

                seen_ids.add(query_id)

                query["id"] = query_id
                query["query"] = query_text
                query["query_group"] = query_group

                query.setdefault(
                    "region",
                    "GLOBAL",
                )

                query.setdefault(
                    "languages",
                    [],
                )

                query.setdefault(
                    "monitoring_type",
                    "GENERAL",
                )

                query.setdefault(
                    "platforms",
                    list(self.SUPPORTED_PLATFORMS),
                )

                query.setdefault(
                    "platform_queries",
                    {},
                )

                query.setdefault(
                    "limits",
                    {},
                )

                query.setdefault(
                    "max_pages",
                    {},
                )

                query["config_file"] = file.name

                query_list.append(query)

        return query_list

    # ==================================================
    # PLATFORM CONFIGURATION
    # ==================================================

    def is_platform_enabled(
        self,
        query: Dict,
        platform: str,
    ) -> bool:

        platform = platform.upper()

        if platform not in self.SUPPORTED_PLATFORMS:
            return False

        platforms = query.get(
            "platforms",
            self.SUPPORTED_PLATFORMS,
        )

        return platform in {
            str(item).upper()
            for item in platforms
        }

    def get_platform_query(
        self,
        query: Dict,
        platform: str,
    ) -> Optional[str]:

        platform = platform.upper()

        if not self.is_platform_enabled(
            query,
            platform,
        ):
            return None

        platform_queries = query.get(
            "platform_queries",
            {},
        )

        platform_queries = {
            str(key).upper(): value
            for key, value in platform_queries.items()
        }

        query_text = platform_queries.get(
            platform,
            query.get("query", ""),
        )

        return str(query_text or "").strip() or None

    # ==================================================
    # COLLECTION LIMITS
    # ==================================================

    def get_platform_limit(
        self,
        query: Dict,
        platform: str,
    ) -> int:

        platform = platform.upper()

        default_limit = self.DEFAULT_LIMITS.get(
            platform,
            10,
        )

        limits = {
            str(key).upper(): value
            for key, value in query.get(
                "limits",
                {},
            ).items()
        }

        try:
            limit = int(
                limits.get(
                    platform,
                    default_limit,
                )
            )

        except (TypeError, ValueError):
            limit = default_limit

        minimum = 10 if platform == "X" else 1

        return max(
            minimum,
            min(limit, 100),
        )

    def get_platform_max_pages(
        self,
        query: Dict,
        platform: str,
    ) -> int:

        platform = platform.upper()

        pages = {
            str(key).upper(): value
            for key, value in query.get(
                "max_pages",
                {},
            ).items()
        }

        try:
            value = int(
                pages.get(
                    platform,
                    self.DEFAULT_MAX_PAGES,
                )
            )

        except (TypeError, ValueError):
            value = self.DEFAULT_MAX_PAGES

        return max(
            1,
            min(value, 10),
        )

    # ==================================================
    # QUERY STATISTICS
    # ==================================================

    def get_query_count(self) -> int:

        return len(
            self.load_queries()
        )

    def get_query_ids(self) -> List[str]:

        return [
            query["id"]
            for query in self.load_queries()
        ]

    def get_platform_queries(
        self,
        platform: str,
    ) -> List[Dict]:

        return [
            query
            for query in self.load_queries()
            if self.is_platform_enabled(
                query,
                platform,
            )
        ]

