import json
import tempfile
import unittest
from datetime import datetime,timezone
from pathlib import Path
from analysis import publisher_narrative_context as p
from analysis import publisher_semantics as s

NOW=datetime(2026,12,21,15,tzinfo=timezone.utc)

def fixture_record(i,platform="facebook",day="2026-12-19"):
    return {"platform":platform,"source_class":"public_editorial_publisher",
            "published_at":day+"T08:30:00+00:00",
            "text":"Public discussion of immigration policy in editorial publication "+str(i)}

def raw(rows):
    return json.dumps({"authorized":True,"scope":"public_publisher_original_publications","records":rows})

class PublisherTests(unittest.TestCase):
    def test_require_scope(self):
        for rec in (dict(fixture_record(0),author="bad"),dict(fixture_record(0),source_class="facebook_group"),dict(fixture_record(0),source_class="personal_account"),dict(fixture_record(0),platform="unknown")):
            with self.assertRaises((ValueError,TypeError)):
                p.load_batch(raw([rec]),NOW)
    def test_utc_and_dedup(self):
        a=fixture_record(0)
        a["published_at"]="2026-12-19T00:30:00+02:00"
        rows=p.load_batch(raw([a,a]),NOW)
        self.assertEqual(len(rows),1)
        self.assertEqual(rows[0][1],"2026-12-18")
    def test_outside_window(self):
        for day in ("2026-10-01","2026-12-22"):
            with self.assertRaises(ValueError):
                p.load_batch(raw([fixture_record(0,day=day)]),NOW)
    def test_small_sample(self):
        rows=p.load_batch(raw([fixture_record(i) for i in range(4)]),NOW)
        r=p.aggregate(rows,None,NOW,lambda _:self.fail("must not run model"))
        self.assertEqual(r["status"],"SMALL_SAMPLE")
        self.assertIsNone(r["publisher"]["platform_texts"]["facebook"])
    def test_context_only(self):
        r=p.aggregate(None,None,NOW,lambda _:self.fail("must not run model"))
        self.assertEqual(r["status"],"NO_PUBLISHER_BATCH")
        self.assertIsNone(r["publisher"])
    def test_aggregate_time_offsets_and_no_text(self):
        rows=p.load_batch(raw([fixture_record(i) for i in range(5)]+
            [fixture_record(i,"reddit","2026-12-20") for i in range(6)]+
            [fixture_record(i,"x") for i in range(4)]),NOW)
        r=p.aggregate(rows,None,NOW,lambda texts:["policy_legal"]*len(texts))
        theme=r["publisher"]["themes"][0]
        self.assertEqual(theme["platforms_with_reportable_cells"],2)
        self.assertEqual(theme["first_reportable_days"][1]["day_offset"],1)
        self.assertNotIn("editorial publication",json.dumps(r))
        self.assertFalse(r["causal_transfer_inferred"])
    def test_invalid_model_label(self):
        rows=p.load_batch(raw([fixture_record(i) for i in range(5)]),NOW)
        with self.assertRaises(ValueError):
            p.aggregate(rows,None,NOW,lambda _:["fake"]*5)
    def test_model_thresholds(self):
        self.assertEqual(s.choose([.7,.1,.2,.3]),"policy_legal")
        self.assertEqual(s.choose([.7,.68,.2,.3]),"uncertain")
    def test_existing_context_selects_broad_themes(self):
        d={"schema_version":1,"status":"OK","method":"related_theme_context_v1","narrative_identity_matched":False,
           "window_start_utc_day":"2026-12-14","window_end_utc_day":"2026-12-21",
           "facebook_usable":8,"other_platform_cell_posts":{x:10 for x in p.PLATFORMS[1:]},
           "themes":[{"theme":t,"facebook_hits":1,"other_platform_topic_posts":{x:2 for x in p.PLATFORMS[1:]}} for t in ("policy_legal","humanitarian","border_security")]}
        with tempfile.TemporaryDirectory() as tmp:
            f=Path(tmp)/"context.json";f.write_text(json.dumps(d))
            result=p.base_context(f)
        self.assertEqual(set(result["themes"]),{"policy_legal","humanitarian"})
        self.assertFalse(result["comparable_publication_times"])

if __name__=="__main__":
    unittest.main()
