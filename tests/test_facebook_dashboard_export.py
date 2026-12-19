import json
from datetime import datetime, timezone
from pathlib import Path
import sqlite3
import tempfile
import unittest

from database.facebook_aggregates import save_snapshot
from dashboard.export_facebook_aggregates import build_export, write_export

def sample(stamp):
    return dict(schema_version=1, collector_version="2.2", platform="facebook", mode="collect",
        status="OK", generated_at=stamp, aggregation_scope="bounded_sample",
        representative_sample=False, sample_window_days=7, approved_groups=1,
        posts_per_group_requested=10, rows_received=5, duplicate_rows=0, invalid_rows=0,
        older_than_7_days=0, empty_text_rows=1, unrelated_rows=2, migration_keyword_matches=2,
        usable_text_rows=4, classification_method="multilingual_keyword_screen_v1",
        language_estimates=dict(en=2,ru=0,ar=0,fr=0,es=0,other=0,unknown=0),
        keyword_topic_hits=dict(policy_legal=1,humanitarian=0,public_discourse=1,border_security=0),
        private_field="DO NOT EXPORT")

class ExportTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.path=Path(self.temp.name)/"db.sqlite"
        with sqlite3.connect(self.path) as c:
            for t in ("posts","collected_posts","monitor_runs"):
                c.execute(f"CREATE TABLE {t}(id INTEGER)")
        self.now=datetime(2026,12,18,12,tzinfo=timezone.utc)

    def test_no_table(self):
        before=self.path.read_bytes()
        doc=build_export(self.path,self.now)
        self.assertEqual(doc["status"],"NO_DATA")
        self.assertIsNone(doc["latest"])
        self.assertEqual(before,self.path.read_bytes())

    def test_latest_per_day_minimized(self):
        for i,stamp in enumerate(("2026-12-17T01:00:00+00:00","2026-12-18T02:00:00+00:00","2026-12-18T03:00:00+00:00","2026-11-01T04:00:00+00:00"),1):
            save_snapshot(self.path,str(i),sample(stamp))
        before=self.path.read_bytes()
        d=build_export(self.path,self.now)
        self.assertEqual(d["latest"]["generated_at"],"2026-12-18T03:00:00+00:00")
        self.assertEqual(len(d["daily_history"]),2)
        self.assertNotIn("private_field",json.dumps(d))
        self.assertNotIn("workflow_run_id",json.dumps(d))
        self.assertEqual(before,self.path.read_bytes())
        out=self.path.parent/"out.json"
        write_export(d,out)
        self.assertEqual(json.loads(out.read_text()),d)

    def test_history_labels_classifier_transition(self):
        save_snapshot(self.path,"1",sample("2026-12-17T02:00:00+00:00"))
        save_snapshot(self.path,"2",dict(sample("2026-12-18T02:00:00+00:00"),
            collector_version="2.3",classification_method="shared_migration_lexicon_v2"))
        d=build_export(self.path,self.now)
        self.assertEqual([x["classification_method"] for x in d["daily_history"]],
            ["multilingual_keyword_screen_v1","shared_migration_lexicon_v2"])
        self.assertEqual(d["latest"]["collector_version"],"2.3")

    def test_two_slots_replace_earlier_sample_not_sum_all_runs(self):
        self.now=datetime(2026,12,18,23,tzinfo=timezone.utc)
        for i,stamp in enumerate(("2026-12-18T06:00:00+00:00",
                                  "2026-12-18T11:59:59+00:00",
                                  "2026-12-18T12:00:00+00:00",
                                  "2026-12-18T18:00:00+00:00"),1):
            save_snapshot(self.path,str(i),sample(stamp))
        d=build_export(self.path,self.now)
        day=d["daily_slot_history"][0]
        self.assertEqual(day["sample_count"],2)
        self.assertEqual(day["rows_received"],10)
        self.assertEqual(day["requested_rows"],20)
        self.assertEqual(day["usable_text_rows"],8)
        self.assertEqual(day["migration_keyword_matches"],4)
        self.assertEqual(day["morning"]["generated_at"],"2026-12-18T11:59:59+00:00")
        self.assertEqual(day["evening"]["generated_at"],"2026-12-18T18:00:00+00:00")
        self.assertFalse(d["daily_slot_counts_are_unique_posts"])
        self.assertEqual(d["daily_history"][0]["rows_received"],5)
        self.assertEqual(d["latest"]["rows_received"],5)

    def test_missing_slot_not_zero_and_empty_snapshot_distinct(self):
        save_snapshot(self.path,"1",sample("2026-12-17T18:00:00+00:00"))
        empty=dict(sample("2026-12-18T06:00:00+00:00"),status="EMPTY",
                   rows_received=0,empty_text_rows=0,unrelated_rows=0,
                   migration_keyword_matches=0,usable_text_rows=0,
                   language_estimates=dict(en=0,ru=0,ar=0,fr=0,es=0,other=0,unknown=0),
                   keyword_topic_hits=dict(policy_legal=0,humanitarian=0,public_discourse=0,border_security=0))
        save_snapshot(self.path,"2",empty)
        a,b=build_export(self.path,self.now)["daily_slot_history"]
        self.assertIsNone(a["morning"])
        self.assertEqual(a["sample_count"],1)
        self.assertIsNone(b["evening"])
        self.assertEqual(b["sample_count"],1)
        self.assertEqual(b["morning"]["rows_received"],0)

    def test_mixed_classifiers_do_not_pool_hits(self):
        self.now=datetime(2026,12,18,23,tzinfo=timezone.utc)
        save_snapshot(self.path,"1",sample("2026-12-18T06:00:00+00:00"))
        save_snapshot(self.path,"2",dict(sample("2026-12-18T18:00:00+00:00"),
            collector_version="2.3",classification_method="shared_migration_lexicon_v2"))
        d=build_export(self.path,self.now)
        day=d["daily_slot_history"][0]
        self.assertIsNone(day["migration_keyword_matches"])
        self.assertEqual(day["rows_received"],10)
        self.assertEqual(day["morning"]["migration_keyword_matches"],2)
        self.assertEqual(day["evening"]["migration_keyword_matches"],2)
        self.assertEqual(len(day["classification_methods"]),2)

    def test_old_snapshot_retained_without_history(self):
        save_snapshot(self.path,"1",sample("2026-11-01T04:00:00+00:00"))
        doc=build_export(self.path,self.now)
        self.assertEqual(doc["status"],"OK")
        self.assertEqual(doc["daily_slot_history"],[])
        self.assertEqual(doc["daily_history"],[])

    def test_missing_database_no_creation(self):
        path=self.path.parent/"missing.db"
        with self.assertRaises(ValueError):
            build_export(path,self.now)
        self.assertFalse(path.exists())

    def test_invalid_sample_rejected(self):
        save_snapshot(self.path,"1",sample("2026-12-18T02:00:00+00:00"))
        with sqlite3.connect(self.path) as c:
            c.execute("UPDATE facebook_collection_snapshots SET aggregate_json='{}'")
        with self.assertRaises(ValueError):
            build_export(self.path,self.now)

if __name__=="__main__":
    unittest.main()


