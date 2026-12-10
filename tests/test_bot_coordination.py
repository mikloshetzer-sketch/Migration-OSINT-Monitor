"""
Migration OSINT Monitor
Automated tests for Bot & Coordination Analysis V1.
"""

import unittest

from datetime import datetime, timedelta, timezone

from analysis.bot_coordination import (
    analyze,
    normalize,
    author_key,
    as_utc
)


BASE_TIME = datetime(
    2026, 12, 1, 10, 0,
    tzinfo=timezone.utc
)

TEST_TEXT = (
    "This is a repeated synthetic test message "
    "created for coordination detection testing."
)


def make_post(
    author,
    minutes=0,
    source="X",
    text=TEST_TEXT
):

    timestamp = BASE_TIME + timedelta(
        minutes=minutes
    )

    return {
        "source": source,
        "source_post_id":
            f"{source}-{author}-{minutes}",
        "author": author,
        "text": text,
        "published_at": timestamp.isoformat(),
        "url": None
    }


class TestBotCoordination(unittest.TestCase):

    # ======================================================
    # 1. TEXT NORMALIZATION
    # ======================================================

    def test_text_normalization(self):

        first = (
            "Example TEST message! "
            "https://example.com/1"
        )

        second = (
            "example test message "
            "https://example.com/2"
        )

        self.assertEqual(
            normalize(first),
            normalize(second)
        )

    # ======================================================
    # 2. COORDINATED ACTIVITY
    # ======================================================

    def test_coordinated_activity(self):

        posts = [
            make_post("author_a", 0),
            make_post("author_b", 10),
            make_post("author_c", 20)
        ]

        result = analyze(posts)

        self.assertEqual(
            result["coordination_signal_groups"],
            1
        )

        self.assertEqual(
            result["signals"][0]["distinct_authors"],
            3
        )

    # ======================================================
    # 3. SINGLE AUTHOR FALSE POSITIVE
    # ======================================================

    def test_single_author_not_coordination(self):

        posts = [
            make_post("author_a", 0),
            make_post("author_a", 10),
            make_post("author_a", 20)
        ]

        result = analyze(posts)

        self.assertEqual(
            result["coordination_signal_groups"],
            0
        )

    # ======================================================
    # 4. TIME WINDOW
    # ======================================================

    def test_outside_time_window(self):

        posts = [
            make_post("author_a", 0),
            make_post("author_b", 70),
            make_post("author_c", 140)
        ]

        result = analyze(
            posts,
            window_minutes=60
        )

        self.assertEqual(
            result["coordination_signal_groups"],
            0
        )

    # ======================================================
    # 5. CROSS-PLATFORM COORDINATION
    # ======================================================

    def test_cross_platform_coordination(self):

        posts = [
            make_post("author_a", 0, "X"),
            make_post("author_b", 10, "Telegram"),
            make_post("author_c", 20, "Reddit")
        ]

        result = analyze(posts)

        self.assertEqual(
            result["cross_platform_signals"],
            1
        )

        self.assertTrue(
            result["signals"][0]["cross_platform"]
        )

    # ======================================================
    # 6. UNKNOWN AUTHOR
    # ======================================================

    def test_unknown_author_excluded(self):

        posts = [
            make_post("unknown", 0),
            make_post("[deleted]", 10),
            make_post("author_c", 20)
        ]

        result = analyze(posts)

        self.assertEqual(
            result["analyzed_posts"],
            1
        )

        self.assertEqual(
            result["excluded_posts"]["missing_author"],
            2
        )

    # ======================================================
    # 7. SHORT TEXT
    # ======================================================

    def test_short_text_excluded(self):

        posts = [
            make_post("author_a", 0, text="Hello"),
            make_post("author_b", 10, text="Hello"),
            make_post("author_c", 20, text="Hello")
        ]

        result = analyze(posts)

        self.assertEqual(
            result["coordination_signal_groups"],
            0
        )

        self.assertEqual(
            result["excluded_posts"]["short_text"],
            3
        )

    # ======================================================
    # 8. PLATFORM IDENTITY SEPARATION
    # ======================================================

    def test_platform_identity_separation(self):

        first = make_post(
            "same_username", 0, "X"
        )

        second = make_post(
            "same_username", 0, "Telegram"
        )

        self.assertNotEqual(
            author_key(first),
            author_key(second)
        )

    # ======================================================
    # 9. EMPTY DATASET
    # ======================================================

    def test_empty_dataset(self):

        result = analyze([])

        self.assertEqual(
            result["total_posts"],
            0
        )

        self.assertEqual(
            result["coordination_signal_groups"],
            0
        )

    # ======================================================
    # 10. INVALID TIMESTAMP
    # ======================================================

    def test_invalid_timestamp(self):

        self.assertIsNone(
            as_utc("invalid-date")
        )

        self.assertIsNone(
            as_utc(None)
        )

    # ======================================================
    # 11. DAILY AND PLATFORM STATISTICS
    # ======================================================

    def test_daily_platform_statistics(self):

        posts = [
            make_post("author_a", 0, "X"),
            make_post("author_b", 10, "Telegram"),
            make_post("author_c", 20, "Reddit")
        ]

        result = analyze(posts)

        self.assertEqual(
            result["daily_signals"][0]["count"],
            1
        )

        self.assertEqual(
            result["signal_platform_counts"]["X"],
            1
        )

        self.assertEqual(
            result["signal_platform_counts"]["TELEGRAM"],
            1
        )

        self.assertEqual(
            result["signal_platform_counts"]["REDDIT"],
            1
        )


if __name__ == "__main__":
    unittest.main()
