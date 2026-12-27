import hashlib
import json
from datetime import datetime, timezone
from pathlib import Path
import sqlite3
import tempfile
import unittest
from analysis import publisher_db_adapter as p

NOW=datetime(2026,12,27,15,tzinfo=timezone.utc)
TEXT="An editorial report on public-library policy and funding for reading programs."

def ref(i,platform="x",text=TEXT):
    return {"platform":platform,"source_post_id":str(i),
            "source_class":"public_editorial_publisher",
            "content_sha256":hashlib.sha256(text.encode()).hexdigest()}

def manifest(rows):
    return json.dumps({"authorized":True,"scope":p.SCOPE,"records":rows})

class AdapterTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory()
        self.db=Path(self.tmp.name)/"test.db"
        with sqlite3.connect(self.db) as c:
            c.execute("CREATE TABLE collected_posts(source TEXT, source_post_id TEXT,text TEXT,published_at TEXT,is_noise INTEGER,is_operational INTEGER)")
            c.executemany("INSERT INTO collected_posts VALUES(?,?,?,?,?,?)",
                          [("X",str(i),TEXT,"2026-12-26 10:00:00",0,0) for i in range(1,7)]+
                          [("X","8",TEXT,"2026-12-26 10:00:00",0,1),
                           ("X","9","Changed "+TEXT,"2026-12-26 10:00:00",0,0),
                           ("X","10",TEXT,"2026-10-26 10:00:00",0,0)])
    def tearDown(self):
        self.tmp.cleanup()
    def test_no_manifest(self):
        r=p.audit(self.db,"",NOW)
        self.assertEqual(r["status"],"NO_REVIEW_MANIFEST")
        self.assertIsNone(r["eligible_records"])
    def test_eligible_and_untouched(self):
        before=self.db.read_bytes()
        r=p.audit(self.db,manifest([ref(i) for i in range(1,6)]),NOW)
        self.assertEqual(r["eligible_records"],5)
        self.assertEqual(r["eligible_by_platform"]["x"],5)
        self.assertEqual(r["status"],"READY_FOR_AGGREGATE")
        self.assertIsNone(r["verified_reshares"])
        self.assertNotIn(TEXT,json.dumps(r))
        self.assertNotIn("source_post_id",json.dumps(r))
        self.assertEqual(before,self.db.read_bytes())
    def test_fail_closed(self):
        batch,why=p.eligible_batch(self.db,p.parse_manifest(manifest([ref(8),ref(9),ref(10),ref(11)])),NOW)
        self.assertEqual(batch["records"],[])
        self.assertEqual(why,{"excluded":1,"review_changed":1,"outside_window":1,"missing_or_ambiguous":1})
    def test_manifest_validation(self):
        for r in [dict(ref(1),source_class="personal_account"),dict(ref(1),extra="x"),dict(ref(1),content_sha256="bad")]:
            with self.assertRaises(p.AdapterError): p.parse_manifest(manifest([r]))
        with self.assertRaises(p.AdapterError): p.parse_manifest(manifest([ref(1),ref(1)]))
    def test_missing_database(self):
        with self.assertRaises(p.AdapterError):
            p.audit(Path(self.tmp.name)/"missing.db","",NOW)
    def test_small_cell_hidden(self):
        r=p.audit(self.db,manifest([ref(1)]),NOW)
        self.assertEqual(r["status"],"INSUFFICIENT_REVIEWED_SAMPLE")
        self.assertIsNone(r["eligible_records"])

if __name__=="__main__":
    unittest.main()
