
"""Automated classification tests for Regional Intelligence V13.3."""

import json
import unittest
from pathlib import Path

from analysis.intelligence_enrichment import (
    IntelligenceEnrichment,
    normalize_enriched
)

from analysis.location_extractor import LocationExtractor


ROOT = Path(__file__).resolve().parent


class TestIntelligenceEnrichment(unittest.TestCase):

    @classmethod
    def setUpClass(cls):

        cls.rules = json.loads(
            (ROOT / "intelligence_rules.json")
            .read_text(encoding="utf-8")
        )

        cls.engine = IntelligenceEnrichment(cls.rules)

        cls.locations = LocationExtractor()

    def check_classification(
        self,
        text,
        regions=(),
        topics=(),
        countries=(),
        excluded_regions=()
    ):

        result = self.engine.classify(text)

        for region in regions:
            self.assertIn(region, result["regions"])

        for topic in topics:
            self.assertIn(topic, result["topics"])

        for country in countries:
            self.assertIn(country, result["countries"])

        for region in excluded_regions:
            self.assertNotIn(region, result["regions"])

        return result

    def test_english_mediterranean(self):

        self.check_classification(
            "Migrant arrivals in Ceuta and border controls.",
            regions=["WESTERN_MEDITERRANEAN"],
            topics=["migration_routes", "border_security"]
        )

    def test_russian_migration_policy(self):

        self.check_classification(
            "В России обсуждают изменения миграционного законодательства.",
            topics=["migration_policy"],
            countries=["RU"],
            excluded_regions=["EASTERN_LAND_BORDER"]
        )

    def test_russian_balkan_route(self):

        self.check_classification(
            "Мигранты на балканском маршруте в Сербии.",
            regions=["WESTERN_BALKANS"],
            countries=["RS"]
        )

    def test_russian_eastern_border(self):

        self.check_classification(
            "Пограничники на польско-белорусской границе.",
            regions=["EASTERN_LAND_BORDER"],
            topics=["border_security"]
        )

    def test_russian_hybrid_threat(self):

        self.check_classification(
            "Инструментализация миграции и гибридные угрозы.",
            topics=["security_related"]
        )

    def test_russian_smuggling(self):

        self.check_classification(
            "Организация незаконной миграции в России.",
            topics=["human_smuggling"],
            countries=["RU"]
        )

    def test_russian_trafficking(self):

        self.check_classification(
            "Жертвы торговли людьми и принудительный труд.",
            topics=["human_trafficking"]
        )

    def test_russian_canary_islands(self):

        self.check_classification(
            "Прибытие мигрантов на Канарских островах.",
            regions=["WESTERN_AFRICAN_ROUTE"],
            topics=["migration_routes"]
        )

    def test_arabic_ceuta(self):

        self.check_classification(
            "وصول المهاجرين إلى سبتة",
            regions=["WESTERN_MEDITERRANEAN"],
            topics=["migration_routes"]
        )

    def test_arabic_smuggling(self):

        self.check_classification(
            "شبكة لتهريب المهاجرين في المغرب",
            regions=["NORTH_AFRICA"],
            topics=["human_smuggling"],
            countries=["MA"]
        )

    def test_arabic_humanitarian(self):

        self.check_classification(
            "إنقاذ المهاجرين قرب جزيرة كريت",
            regions=["EASTERN_MEDITERRANEAN"],
            topics=["humanitarian_situation"]
        )

    def test_arabic_character_normalization(self):

        self.assertEqual(
            normalize_enriched("إيران"),
            normalize_enriched("ايران")
        )

    def test_arabic_diacritics(self):

        self.assertEqual(
            normalize_enriched("مُهَاجِر"),
            normalize_enriched("مهاجر")
        )

    def test_hungarian_balkan_border(self):

        self.check_classification(
            "Határellenőrzés a szerb-magyar határ térségében.",
            regions=["WESTERN_BALKANS"],
            topics=["border_security"]
        )

    def test_spanish_migration(self):

        self.check_classification(
            "Llegada de migrantes a las Islas Canarias.",
            regions=["WESTERN_AFRICAN_ROUTE"],
            topics=["migration_routes"]
        )

    def test_french_border_security(self):

        self.check_classification(
            "Contrôles aux frontières près de Calais.",
            regions=["ENGLISH_CHANNEL"],
            topics=["border_security"]
        )

    def test_german_migration(self):

        self.check_classification(
            "Irreguläre Migration und Grenzkontrollen.",
            topics=["migration_routes", "border_security"]
        )

    def test_turkish_migration(self):

        self.check_classification(
            "Düzensiz göç ve sınır kontrolü.",
            topics=["migration_routes", "border_security"]
        )

    def test_polish_border(self):

        self.check_classification(
            "Straż graniczna na granicy polsko-białoruskiej.",
            regions=["EASTERN_LAND_BORDER"],
            topics=["border_security"]
        )

    def test_serbian_border(self):

        self.check_classification(
            "Srpsko-mađarska granica.",
            regions=["WESTERN_BALKANS"]
        )

    def test_country_not_route_russia(self):

        self.check_classification(
            "Moscow is the capital of Russia.",
            countries=["RU"],
            excluded_regions=["EASTERN_LAND_BORDER"]
        )

    def test_country_not_route_serbia(self):

        self.check_classification(
            "Serbia won the basketball match.",
            countries=["RS"],
            excluded_regions=["WESTERN_BALKANS"]
        )

    def test_country_not_route_spain(self):

        self.check_classification(
            "Spain won the football match.",
            countries=["ES"],
            excluded_regions=[
                "WESTERN_MEDITERRANEAN",
                "WESTERN_AFRICAN_ROUTE"
            ]
        )

    def test_multiple_regions(self):

        self.check_classification(
            "Migrants arrived in Ceuta and Lampedusa.",
            regions=[
                "WESTERN_MEDITERRANEAN",
                "CENTRAL_MEDITERRANEAN"
            ],
            topics=["migration_routes"]
        )

    def test_url_not_classified(self):

        result = self.engine.classify(
            "Read more at https://example.com/ceuta"
        )

        self.assertNotIn(
            "WESTERN_MEDITERRANEAN",
            result["regions"]
        )

    def test_word_boundaries(self):

        result = self.engine.classify(
            "The word Russianized is used here."
        )

        self.assertNotIn("RU", result["countries"])

    def test_empty_text(self):

        result = self.engine.classify("")

        self.assertEqual(result["regions"], [])
        self.assertEqual(result["topics"], [])
        self.assertEqual(result["countries"], [])

    def test_existing_location_extractor(self):

        result = self.locations.extract_locations(
            "Migrants arrived in Ceuta."
        )

        ids = {
            location["id"]
            for location in result
        }

        self.assertIn("ES_CEUTA", ids)

    def test_existing_russian_location(self):

        result = self.locations.extract_locations(
            "В Москве задержали мигрантов."
        )

        ids = {
            location["id"]
            for location in result
        }

        self.assertIn("RU_MOSCOW", ids)

    def test_original_rules_unchanged(self):

        self.assertEqual(
            self.rules["rules_version"],
            "13.2"
        )

        self.assertEqual(
            self.engine.rules["rules_version"],
            "13.3"
        )

    def test_enrichment_statistics(self):

        stats = self.engine.statistics()

        self.assertEqual(
            stats["region_categories"],
            len(self.rules["regions"])
        )

        self.assertEqual(
            stats["topic_categories"],
            len(self.rules["topics"])
        )

        self.assertGreaterEqual(
            stats["country_categories"],
            30
        )

        self.assertGreater(
            stats["region_keywords"],
            sum(
                len(item["keywords"])
                for item in self.rules["regions"].values()
            )
        )

        self.assertGreater(
            stats["topic_keywords"],
            sum(
                len(item["keywords"])
                for item in self.rules["topics"].values()
            )
        )


if __name__ == "__main__":
    unittest.main(verbosity=2)
