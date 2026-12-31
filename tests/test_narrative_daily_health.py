import json
import sqlite3
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from analysis.narrative_daily_health import decision, latest_archive, source_summary, make_health

NOW = datetime(2026, 12, 31, 7, 30, tzinfo=timezone.utc)

def ago(hours):
    return NOW - timedelta(hours=hours)

class DailyHealthTest(unittest.TestCase):
    def test_no_duplicate_and_skips_noon(self):
        previous = {"generated_at": ago(5).isoformat()}
        self.assertEqual(decision("workflow_run", previous, (ago(6),"2026-12-31"), NOW)[:2], (False,"recent_analysis"))
        self.assertEqual(decision("schedule", previous, (ago(6),"2026-12-31"), NOW)[:2], (False,"recent_analysis"))
        self.assertEqual(decision("workflow_dispatch", previous, (ago(6),"2026-12-31"), NOW)[:2], (True,"manual"))

    def test_late_archive_and_catchup_without_archive(self):
        previous = {"generated_at": ago(5).isoformat()}
        self.assertEqual(decision("workflow_run", previous, (ago(2),"2026-12-31"), NOW)[:2], (True,"new_archive"))
        stale = {"generated_at": ago(25).isoformat()}
        self.assertEqual(decision("schedule",stale,(None,""),NOW)[:2],(True,"recovery"))
        self.assertEqual(decision("schedule",{},(None,""),NOW)[:2],(True,"recovery"))
        self.assertFalse(decision("workflow_run",stale,(None,""),NOW)[0])
        future = {"generated_at": (NOW+timedelta(days=1)).isoformat()}
        self.assertTrue(decision("schedule",future,(None,""),NOW)[0])

    def test_archive_arrived_after_restore_before_timeline(self):
        previous = {"generated_at": ago(1).isoformat(),"daily_health":{"source":{"checked_at":ago(3).isoformat()}}}
        self.assertTrue(decision("workflow_run",previous,(ago(2),"2026-12-31"),NOW)[0])

    def test_new_collection_after_analysis(self):
        previous = {"generated_at":ago(5).isoformat(),"daily_health":{"source":{"checked_at":ago(6).isoformat()}}}
        self.assertEqual(decision("workflow_run",previous,(ago(8),"2026-12-31"),NOW,ago(1))[:2],(True,"new_collection"))
        self.assertFalse(decision("schedule",previous,(ago(8),"2026-12-31"),NOW,ago(7))[0])
        self.assertFalse(decision("schedule",previous,(ago(8),"2026-12-31"),NOW,NOW+timedelta(days=1))[0])

    def test_archive_choice(self):
        with tempfile.TemporaryDirectory() as d:
            root=Path(d)
            for day,stamp in [("2026-12-29",ago(27)),("2026-12-30",ago(8)),("2026-12-31",ago(3)),("2027-01-01",NOW+timedelta(days=1))]:
                (root/(day+".json")).write_text(json.dumps({"snapshot_date":day,"generated_at":stamp.isoformat()}))
            (root/"2026-12-28.json").write_text("bad")
            self.assertEqual(latest_archive(root,NOW),(ago(3),"2026-12-31"))

    def test_readonly_and_watermark(self):
        with tempfile.TemporaryDirectory() as d:
            path=Path(d)/"source.db"
            with sqlite3.connect(path) as db:
                db.execute("CREATE TABLE collected_posts(source, first_collected_at, last_collected_at)")
                db.executemany("INSERT INTO collected_posts VALUES (?,?,?)",[
                    ("X",ago(10).isoformat(),ago(1).isoformat()),
                    ("telegram",ago(3).isoformat(),ago(2).isoformat()),
                    ("other",ago(8).isoformat(),ago(1).isoformat())])
            before=path.read_bytes()
            first=source_summary(path,{})
            self.assertEqual(first["records"],3)
            self.assertEqual(first["platform_records"]["x"],1)
            self.assertEqual(first["other_records"],1)
            self.assertIsNone(first["new_first_seen_since_previous_watermark"])
            self.assertEqual(source_summary(path,{"daily_health":{"source":first}})["new_first_seen_since_previous_watermark"],0)
            self.assertEqual(before,path.read_bytes())
            with sqlite3.connect(path) as db:
                db.execute("INSERT INTO collected_posts VALUES ('REDDIT',?,?)",(ago(1).isoformat(),ago(1).isoformat()))
            second=source_summary(path,{"daily_health":{"source":first}})
            self.assertEqual(second["new_first_seen_since_previous_watermark"],1)
            self.assertEqual(second["records"],4)
            self.assertEqual(second["platform_records"]["reddit"],1)

    def test_health_metrics_and_old_cache_rejection(self):
        source={"records":100,"latest_collected_at":ago(1).isoformat()}
        timeline={"corpus_topic_summary":{"source_eligible_keys":90,"compatible_vector_posts":85,"classified":40,"unclassified_with_vector":45},"clusters":10,"cross_platform_clusters":3}
        comparison={"eligible_engine_keys":95,"processed":10,"new_embeddings":5,"comparisons":100}
        h=make_health(timeline,source,comparison,{},"schedule","recovery","migration-osint-db-123","456")
        self.assertEqual(h["classification"]["without_current_vector"],5)
        self.assertEqual(h["comparison"]["processed_this_run"],10)
        self.assertEqual(h["comparison"]["pending_after_run"],0)
        self.assertEqual(h["groups"],10)
        with self.assertRaises(ValueError):
            make_health(timeline,source,comparison,{"daily_health":{"source":{"latest_collected_at":NOW.isoformat()}}},"schedule","recovery","migration-osint-db-123","456")
        with self.assertRaises(ValueError):
            make_health(timeline,{"records":20},comparison,{},"schedule","recovery","migration-osint-db-123","456")

if __name__=="__main__":
    unittest.main()
