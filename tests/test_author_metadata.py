"""Run without network or a production database."""
import sqlite3
import unittest

from database.author_metadata import (
    author_metadata_summary,
    create_author_metadata_schema,
    extract_author_metadata,
    store_author_metadata,
)


class AuthorMetadataTest(unittest.TestCase):
    def setUp(self):
        self.db = sqlite3.connect(":memory:")
        self.addCleanup(self.db.close)
        self.db.execute(
            "CREATE TABLE collected_posts (source TEXT, source_post_id TEXT, text TEXT, PRIMARY KEY(source, source_post_id))"
        )
        self.db.execute("INSERT INTO collected_posts VALUES ('X', '1', 'original')")
        self.db.commit()
        create_author_metadata_schema(self.db.execute)
        create_author_metadata_schema(self.db.execute)

    def store(self, post, source="X", key="1"):
        store_author_metadata(self.db.execute, post, source, key)

    def metadata(self):
        return self.db.execute(
            "SELECT source, source_post_id, author_display_name, author_platform_id "
            "FROM collected_post_author_metadata ORDER BY source, source_post_id"
        ).fetchall()

    def test_unicode_and_original_table(self):
        self.store({"author": "sample", "author_name": "قناة الأخبار", "author_id": "123"})
        self.store({"author": "news", "author_name": "Новости региона", "author_id": 321}, "TELEGRAM", "1")
        self.assertEqual(self.metadata(), [
            ("TELEGRAM", "1", "Новости региона", "321"),
            ("X", "1", "قناة الأخبار", "123")
        ])
        self.assertEqual(self.db.execute("SELECT * FROM collected_posts").fetchall(), [("X", "1", "original")])
        self.assertEqual(author_metadata_summary(self.db.execute), [("TELEGRAM", 1, 1, 1), ("X", 1, 1, 1)])

    def test_repeat_and_missing_metadata(self):
        self.store({"author": "sample", "author_name": "First name", "author_id": "123"})
        self.store({"author": "sample", "author_name": "Second name", "author_id": "123"})
        self.store({"author": "sample", "author_name": "sample", "author_id": "123"})
        self.store({"author": "sample", "author_name": None, "author_id": None})
        self.assertEqual(self.metadata(), [("X", "1", "Second name", "123")])

    def test_fallbacks_and_unsupported_sources(self):
        self.assertEqual(extract_author_metadata({"author": "foo", "author_name": "foo", "author_id": "foo"}, "TELEGRAM"), (None, None))
        self.assertEqual(extract_author_metadata({"author": "42", "author_name": "42", "author_id": 42}, "X"), (None, "42"))
        self.store({"author_name": "Other", "author_id": "8"}, "REDDIT")
        self.store({"author_name": "Other", "author_id": "8"}, "MASTODON")
        self.assertEqual(self.metadata(), [])

    def test_conflicting_account_id_does_not_merge(self):
        self.store({"author_name": "Original", "author_id": "123"})
        self.store({"author_name": "Conflict", "author_id": "456"})
        self.assertEqual(self.metadata(), [("X", "1", "Original", "123")])

    def test_only_real_observed_id_or_name(self):
        self.store({"author_id": "42"}, "X", "id-only")
        self.store({"author_name": "Actual display name"}, "TELEGRAM", "name-only")
        self.assertEqual(self.metadata(), [
            ("TELEGRAM", "name-only", "Actual display name", None),
            ("X", "id-only", None, "42"),
        ])

    def test_transaction_rollback(self):
        self.store({"author_name": "Temporary", "author_id": "42"})
        self.db.rollback()
        self.assertEqual(self.metadata(), [])


if __name__ == "__main__":
    unittest.main()
