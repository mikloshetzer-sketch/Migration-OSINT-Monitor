
"""
Migration OSINT Monitor

File:
analysis/keyword_filter.py

Version: 2.0

Multilingual keyword recognition and contextual
classification for migration OSINT monitoring.

Backward compatible with the original KeywordFilter.
"""

import json
import re
import unicodedata

from pathlib import Path
from typing import Dict, List


class KeywordFilter:

    def __init__(self):

        config_dir = (
            Path(__file__).resolve().parent.parent
            / "config"
        )

        keywords_file = (
            config_dir / "keywords.json"
        )

        with open(
            keywords_file,
            "r",
            encoding="utf-8",
        ) as file:

            self.keywords = json.load(file)

        self.legacy_keywords = (
            self.keywords.get("migration", [])
        )

        self.language_keywords = (
            self.keywords.get(
                "migration_by_language", {}
            )
        )

        self.geography_keywords = (
            self.keywords.get("geography", {})
        )

        self.operational_keywords = (
            self.keywords.get("operational", {})
        )

        self.influence_keywords = (
            self.keywords.get("influence", {})
        )

        self.platform_keywords = (
            self.keywords.get("platforms", [])
        )

        self.ambiguous_keywords = (
            self.keywords.get("ambiguous", [])
        )

    # ==================================================
    # TEXT NORMALIZATION
    # ==================================================

    @staticmethod
    def normalize_text(text: str) -> str:

        if not text:
            return ""

        text = unicodedata.normalize(
            "NFKC",
            str(text),
        )

        text = text.casefold()

        text = text.replace("\u200c", " ")
        text = text.replace("\u200d", "")
        text = text.replace("\u0640", "")

        text = text.replace("’", "'")
        text = text.replace("‘", "'")

        # Normalize Arabic letter variants.

        text = text.translate(
            str.maketrans({
                "أ": "ا",
                "إ": "ا",
                "آ": "ا",
                "ى": "ي",
                "ی": "ي",
                "ک": "ك",
            })
        )

        # Remove optional Arabic diacritics.

        text = re.sub(
            r"[\u064b-\u065f\u0670]",
            "",
            text,
        )

        text = re.sub(
            r"\s+",
            " ",
            text,
        )

        return text.strip()

    # ==================================================
    # KEYWORD MATCHING
    # ==================================================

    def _find_matches(
        self,
        normalized_text: str,
        keywords: List[str],
    ) -> List[str]:

        matches = []
        seen = set()

        for keyword in keywords:

            if not isinstance(keyword, str):
                continue

            normalized_keyword = (
                self.normalize_text(keyword)
            )

            if not normalized_keyword:
                continue

            if normalized_keyword in seen:
                continue

            # Preserve the original substring matching
            # behavior for multilingual word variants.

            if normalized_keyword in normalized_text:

                matches.append(keyword)
                seen.add(normalized_keyword)

        return matches

    def _find_group_matches(
        self,
        normalized_text: str,
        groups: Dict,
    ) -> Dict:

        result = {}

        for group, keywords in groups.items():

            if not isinstance(keywords, list):
                continue

            matches = self._find_matches(
                normalized_text,
                keywords,
            )

            if matches:
                result[group] = matches

        return result

    # ==================================================
    # BACKWARD COMPATIBILITY
    # ==================================================

    def contains_migration_keyword(
        self,
        text: str,
    ) -> bool:

        if not text:
            return False

        normalized_text = (
            self.normalize_text(text)
        )

        # Original migration keyword list.

        if self._find_matches(
            normalized_text,
            self.legacy_keywords,
        ):
            return True

        # New multilingual migration vocabulary.

        for keywords in (
            self.language_keywords.values()
        ):

            if self._find_matches(
                normalized_text,
                keywords,
            ):
                return True

        return False

    # ==================================================
    # MULTILINGUAL MIGRATION MATCHES
    # ==================================================

    def get_language_matches(
        self,
        text: str,
    ) -> Dict:

        normalized_text = (
            self.normalize_text(text)
        )

        return self._find_group_matches(
            normalized_text,
            self.language_keywords,
        )

    # ==================================================
    # GEOGRAPHIC MATCHES
    # ==================================================

    def get_geography_matches(
        self,
        text: str,
    ) -> Dict:

        normalized_text = (
            self.normalize_text(text)
        )

        return self._find_group_matches(
            normalized_text,
            self.geography_keywords,
        )

    # ==================================================
    # OPERATIONAL MATCHES
    # ==================================================

    def get_operational_matches(
        self,
        text: str,
    ) -> Dict:

        normalized_text = (
            self.normalize_text(text)
        )

        return self._find_group_matches(
            normalized_text,
            self.operational_keywords,
        )

    # ==================================================
    # INFLUENCE MATCHES
    # ==================================================

    def get_influence_matches(
        self,
        text: str,
    ) -> Dict:

        normalized_text = (
            self.normalize_text(text)
        )

        return self._find_group_matches(
            normalized_text,
            self.influence_keywords,
        )

    # ==================================================
    # PLATFORM REFERENCES
    # ==================================================

    def get_platform_matches(
        self,
        text: str,
    ) -> List[str]:

        normalized_text = (
            self.normalize_text(text)
        )

        return self._find_matches(
            normalized_text,
            self.platform_keywords,
        )

    # ==================================================
    # FULL KEYWORD ANALYSIS
    # ==================================================

    def analyze(
        self,
        text: str,
    ) -> Dict:

        normalized_text = (
            self.normalize_text(text)
        )

        legacy_matches = self._find_matches(
            normalized_text,
            self.legacy_keywords,
        )

        language_matches = (
            self._find_group_matches(
                normalized_text,
                self.language_keywords,
            )
        )

        geography_matches = (
            self._find_group_matches(
                normalized_text,
                self.geography_keywords,
            )
        )

        operational_matches = (
            self._find_group_matches(
                normalized_text,
                self.operational_keywords,
            )
        )

        influence_matches = (
            self._find_group_matches(
                normalized_text,
                self.influence_keywords,
            )
        )

        platform_matches = self._find_matches(
            normalized_text,
            self.platform_keywords,
        )

        ambiguous_matches = self._find_matches(
            normalized_text,
            self.ambiguous_keywords,
        )

        migration_related = bool(
            legacy_matches
            or language_matches
        )

        return {
            "version": "2.0",

            "migration_related": (
                migration_related
            ),

            "legacy_matches": (
                legacy_matches
            ),

            "language_matches": (
                language_matches
            ),

            "candidate_languages": list(
                language_matches.keys()
            ),

            "geography_matches": (
                geography_matches
            ),

            "candidate_regions": list(
                geography_matches.keys()
            ),

            "operational_matches": (
                operational_matches
            ),

            "operational_categories": list(
                operational_matches.keys()
            ),

            "influence_matches": (
                influence_matches
            ),

            "influence_categories": list(
                influence_matches.keys()
            ),

            "platform_matches": (
                platform_matches
            ),

            "ambiguous_matches": (
                ambiguous_matches
            ),

            "has_operational_keywords": bool(
                operational_matches
            ),

            "has_influence_keywords": bool(
                influence_matches
            ),

            "has_platform_references": bool(
                platform_matches
            ),

            "has_multilingual_matches": bool(
                language_matches
            ),
        }

