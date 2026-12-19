import json
import sqlite3
import tempfile
import unittest
from pathlib import Path

from database.facebook_aggregates import (
    SnapshotError, clean_summary, preflight, save_snapshot,
)

def sample():
    return dict(schema_version=1,collector_version="2.2",platform="facebook",
        mode="collect",status="OK",generated_at="2026-12-17T12:00:00+00:00",
        aggregation_scope="bounded_sample",representative_sample=False,
        sample_window_days=7,approved_groups=1,posts_per_group_requested=10,
        rows_received=5,duplicate_rows=1,invalid_rows=1,older_than_7_days=0,
        empty_text_rows=1,unrelated_rows=1,migration_keyword_matches=1,usable_text_rows=2,
        classification_method="multilingual_keyword_screen_v1",
        language_estimates=dict(en=1,ru=0,ar=0,fr=0,es=0,other=0,unknown=0),
        keyword_topic_hits=dict(policy_legal=1,humanitarian=0,public_discourse=1,border_security=0))

class TestFacebookAggregates(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.db=Path(self.tmp.name)/"monitor.db"
        with sqlite3.connect(self.db) as c:
            for t in ("posts","collected_posts","monitor_runs"):
                c.execute(f"CREATE TABLE {t}(id INTEGER PRIMARY KEY, existing TEXT)")
                c.execute(f"INSERT INTO {t} VALUES(1,'unchanged')")
    def query(self, sql):
        with sqlite3.connect(self.db) as c:
            return c.execute(sql).fetchall()
    def test_preflight_read_only(self):
        before=self.db.read_bytes()
        preflight(self.db,"123")
        self.assertEqual(self.db.read_bytes(),before)
    def test_preserve_tables_and_minimize(self):
        po=sample()
        po["author"]="PRIVATE_SYNTHETIC"
        po["url"]="https://example.invalid"
        self.assertEqual(save_snapshot(self.db,"123",po),"SAVED")
        for t in ("posts","collected_posts","monitor_runs"):
            self.assertEqual(self.query(f"SELECT * FROM {t}"),[(1,"unchanged")])
        data=json.loads(self.query("SELECT aggregate_json FROM facebook_collection_snapshots")[0][0])
        self.assertNotIn("author",data)
        self.assertNotIn("url",data)
        self.assertEqual(data["migration_keyword_matches"],1)
    def test_idempotence_and_conflict(self):
        save_snapshot(self.db,"123",sample())
        self.assertEqual(save_snapshot(self.db,"123",sample()),"ALREADY_SAVED")
        po=sample();po["generated_at"]="2026-12-18T12:00:00Z"
        with self.assertRaises(SnapshotError):
            save_snapshot(self.db,"123",po)
        with self.assertRaises(SnapshotError):
            preflight(self.db,"123")
        self.assertEqual(self.query("SELECT COUNT(*) FROM facebook_collection_snapshots"),[(1,)])
    def test_reject_bad_inputs_before_write(self):
        for k,v in [("mode","discover"),("rows_received",100),("duplicate_rows",False),
                    ("generated_at","invalid"),("representative_sample",True)]:
            po=sample();po[k]=v
            with self.assertRaises(SnapshotError):
                save_snapshot(self.db,"123",po)
        self.assertEqual(self.query("SELECT name FROM sqlite_master WHERE name='facebook_collection_snapshots'"),[])
    def test_inconsistent_nested_counts(self):
        po=sample();po["language_estimates"]["unknown"]=1
        with self.assertRaises(SnapshotError):
            clean_summary(po)
    def test_missing_database_does_not_create(self):
        path=self.db.parent/"nonexistent.db"
        with self.assertRaises(SnapshotError):
            preflight(path,"123")
        self.assertFalse(path.exists())
    def test_actual_collector_contract(self):
        from datetime import datetime, timezone
        from collectors.facebook_collector import post_summary, report_metadata
        now=datetime(2026,12,17,tzinfo=timezone.utc)
        record={"id":"synthetic","time":"2026-12-16T00:00:00Z",
                "text":"European immigration policy debate"}
        summary=report_metadata(dict(mode="collect",approved_groups=1,
                    posts_per_group_requested=10,
                    **post_summary([record],now,detect=lambda _: "en")),now)
        safe=clean_summary(summary)
        self.assertEqual(safe["rows_received"],1)
        self.assertEqual(safe["migration_keyword_matches"],1)
        self.assertNotIn("synthetic",json.dumps(safe))

    def test_old_and_new_classification_coexist(self):
        old=sample()
        new=dict(old,collector_version="2.3",classification_method="shared_migration_lexicon_v2")
        self.assertEqual(save_snapshot(self.db,"123",old),"SAVED")
        self.assertEqual(save_snapshot(self.db,"124",new),"SAVED")
        self.assertEqual(clean_summary(old)["classification_method"],"multilingual_keyword_screen_v1")
        self.assertEqual(clean_summary(new)["classification_method"],"shared_migration_lexicon_v2")
        with self.assertRaises(SnapshotError):
            clean_summary(dict(new,classification_method=old["classification_method"]))

    def test_empty_snapshot(self):
        po=sample()
        for k in ("rows_received","duplicate_rows","invalid_rows","empty_text_rows",
                   "unrelated_rows","migration_keyword_matches","usable_text_rows"):
            po[k]=0
        po["status"]="EMPTY"
        po["language_estimates"]={k:0 for k in po["language_estimates"]}
        po["keyword_topic_hits"]={k:0 for k in po["keyword_topic_hits"]}
        self.assertEqual(save_snapshot(self.db,"124",po),"SAVED")

if __name__ == "__main__":
    unittest.main()

