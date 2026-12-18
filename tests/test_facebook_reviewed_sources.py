import json
import os
import tempfile
import unittest
from datetime import date, datetime, timezone, timedelta
from pathlib import Path
from unittest.mock import patch

from collectors.facebook_reviewed_sources import (
    load_registry, choose_sources, sample_slot, main,
)
from collectors.facebook_collector import CollectorError

def approved(slug="example", **updates):
    return dict(url="https://www.facebook.com/groups/"+slug+"/",
        source_type="news_media",public_access="verified_public",
        approved=True,reviewed_on="2026-12-17",**updates)

class ReviewedSourcesTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.path=Path(self.tmp.name)/"registry.json"
        self.today=date(2026,12,17)
    def write(self, records):
        self.path.write_text(json.dumps({"schema_version":1,"sources":records}))
    def test_empty_never_collects(self):
        self.write([])
        with patch("collectors.facebook_reviewed_sources.collector_main") as collect:
            self.assertEqual(main(["--registry",str(self.path),"--output",str(self.path.parent/"out.json")]),2)
            collect.assert_not_called()
    def test_export_only_discussion(self):
        row = dict(approved(), source_type="public_policy_discussion", public_access="public_in_export")
        self.write([row])
        self.assertEqual(load_registry(self.path, self.today), [row["url"]])
        self.write([dict(row, source_type="news_media")])
        with self.assertRaises(CollectorError):
            load_registry(self.path, self.today)
        self.write([dict(row, approved=False)])
        with self.assertRaises(CollectorError):
            load_registry(self.path, self.today)

    def test_reject_pending_and_unknown(self):
        for key,value in [("approved",False),("public_access","unverified"),
                          ("source_type","other"),("url","https://facebook.com/profile.php?id=1")]:
            row=approved();row[key]=value;self.write([row])
            with self.assertRaises((CollectorError,ValueError)):
                load_registry(self.path,self.today)
    def test_reject_personal_fields_and_duplicates(self):
        row=approved();row["author"]="Synthetic"
        self.write([row])
        with self.assertRaises(CollectorError):
            load_registry(self.path,self.today)
        self.write([approved(),approved()])
        with self.assertRaises(CollectorError):
            load_registry(self.path,self.today)
    def test_review_expiry(self):
        row=approved();row["reviewed_on"]="2026-01-01"
        self.write([row])
        with self.assertRaises(CollectorError):
            load_registry(self.path,self.today)
    def test_bounded_rotation(self):
        for size in (2,3,4,5,6,7,13,100):
            urls=[str(i) for i in range(size)]
            all_seen=set()
            for offset in range((size+5)//6):
                d=self.today+timedelta(days=offset)
                morning=choose_sources(urls,d,"morning")
                evening=choose_sources(urls,d,"evening")
                self.assertTrue(1<=len(morning)<=3)
                self.assertTrue(1<=len(evening)<=3)
                self.assertFalse(set(morning).intersection(evening))
                self.assertEqual(len(set(morning+evening)),min(size,6))
                all_seen.update(morning+evening)
            self.assertEqual(all_seen,set(urls))
    def test_four_sources_two_per_slot(self):
        urls=["a","b","c","d"]
        morning=choose_sources(urls,self.today,"morning")
        evening=choose_sources(urls,self.today,"evening")
        self.assertEqual((len(morning),len(evening)),(2,2))
        self.assertEqual(set(morning+evening),set(urls))
        self.assertFalse(set(morning)&set(evening))
        self.assertNotEqual(morning,choose_sources(urls,self.today+timedelta(days=1),"morning"))
    def test_slots(self):
        self.assertEqual(sample_slot(datetime(2026,12,18,6,tzinfo=timezone.utc)),"morning")
        self.assertEqual(sample_slot(datetime(2026,12,18,18,tzinfo=timezone.utc)),"evening")
        with self.assertRaises(ValueError):
            choose_sources(["a"],self.today,"wrong")
    def test_one_source_fallback(self):
        for slot in ("morning","evening"):
            self.assertEqual(choose_sources(["a"],self.today,slot),["a"])
            self.assertEqual(choose_sources([],self.today,slot),[])
    def test_wrapper_passes_only_selected_sources(self):
        self.write([approved()])
        def fake_collect(argv):
            self.assertEqual(json.loads(os.environ["FACEBOOK_PUBLIC_GROUP_URLS"]),[approved()["url"]])
            self.assertNotIn("FACEBOOK_TEST_GROUP_URL",os.environ)
            self.assertEqual(argv[:2],["--mode","collect"])
            return 0
        with patch.dict(os.environ,{"FACEBOOK_TEST_GROUP_URL":"old"}):
            with patch("collectors.facebook_reviewed_sources.load_registry",return_value=[approved()["url"]]), patch("collectors.facebook_reviewed_sources.collector_main",side_effect=fake_collect):
                self.assertEqual(main(["--registry",str(self.path),"--output",str(self.path.parent/"out.json")]),0)
            self.assertEqual(os.environ["FACEBOOK_TEST_GROUP_URL"],"old")
    def test_validate_does_not_collect(self):
        self.write([])
        with patch("collectors.facebook_reviewed_sources.collector_main") as collect:
            self.assertEqual(main(["--registry",str(self.path),"--validate"]),0)
            collect.assert_not_called()

if __name__=="__main__":
    unittest.main()
