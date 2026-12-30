import json
import sqlite3
import sys
import tempfile
import unittest
from pathlib import Path
from datetime import datetime, timezone, timedelta
from urllib.parse import urlsplit, parse_qs

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"scripts"))
import inoreader_daily as daily
from analysis.source_ingestion_health import export

NOW=datetime(2026,12,30,12,tzinfo=timezone.utc)
def item(i, body=None):
    return {"id":f"provider-item-{i}", "published":int(NOW.timestamp())-600,
        "timestampUsec":str(int(NOW.timestamp()-300)*1000000), "title":"Editorial report",
        "summary":{"content":body or "<p>Public debate on migration legislation and international refugee protection.</p>"},
        "canonical":[{"href":"https://example.test/editorial/story"}]}
def schema(db):
    with sqlite3.connect(db) as cx:
        cx.execute("""CREATE TABLE collected_posts(id INTEGER PRIMARY KEY, source TEXT NOT NULL,source_post_id TEXT NOT NULL,
            author TEXT,text TEXT NOT NULL,language TEXT,published_at TEXT,url TEXT,first_collected_at TEXT NOT NULL,
            last_collected_at TEXT NOT NULL,collection_count INTEGER NOT NULL,first_query_group TEXT,last_query_group TEXT,
            is_noise INTEGER NOT NULL,is_operational INTEGER NOT NULL,operational_confidence REAL,influence_detected INTEGER NOT NULL,
            UNIQUE(source,source_post_id))""")
        cx.execute("INSERT INTO collected_posts VALUES(1,'X','old',NULL,'Original record',NULL,?,NULL,?,?,1,NULL,NULL,0,0,NULL,0)",(NOW.isoformat(),NOW.isoformat(),NOW.isoformat()))
def feeds():
    return {"subscriptions":[{"id":"feed/editorial","feedType":"facebook","categories":[{"label":"INOREADER_API_TEST"}]}]}
class LiveTest(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory()
        self.db=Path(self.temp.name)/"db.sqlite"
        schema(self.db)
    def tearDown(self): self.temp.cleanup()
    def test_paged_real_import_and_repeat(self):
        def request(path,**kw):
            if path.endswith("subscription/list"):return feeds()
            query=parse_qs(urlsplit(path).query)
            self.assertEqual(query["n"],["100"])
            if "c" not in query:
                return {"items":[item(i) for i in range(13)],"continuation":"page2"}
            return {"items":[item(12),item(13),item(14),{"id":"invalid"},item(15,"short")]}
        sample,r=daily.collect_live("fake",NOW,self.db,"100",request,lambda t: "short" if t.endswith("short") else None)
        self.assertEqual(r["inserted"],15)
        self.assertEqual(r["duplicate_in_run"],1)
        self.assertEqual(r["invalid"],1)
        self.assertTrue(r["coverage_complete"])
        self.assertEqual(sample["items_returned"],10)
        before=export(self.db,NOW)
        self.assertEqual(before["providers"]["inoreader"]["stored_editorial_records"],15)
        self.assertNotIn("provider-item",json.dumps(before))
        self.assertNotIn("Public debate",json.dumps(sample))
        _,r=daily.collect_live("fake",NOW+timedelta(minutes=1),self.db,"101",request,lambda t: "short" if t.endswith("short") else None)
        self.assertEqual(r["inserted"],0)
        self.assertEqual(r["existing"],15)
        with sqlite3.connect(self.db) as cx:
            self.assertEqual(cx.execute("SELECT count(*) FROM collected_posts WHERE source='FACEBOOK' AND author IS NULL AND first_query_group='inoreader_editorial'").fetchone()[0],15)
            self.assertEqual(cx.execute("SELECT min(collection_count),max(collection_count) FROM collected_posts WHERE source='FACEBOOK'").fetchone(),(2,2))
            self.assertEqual(cx.execute("SELECT text FROM collected_posts WHERE source='X'").fetchone()[0],"Original record")
    def test_facebook_metadata_inventory(self):
        from scripts.inoreader_metadata_audit import Audit, safe_report
        a=Audit()
        x=item(1)
        x.update(shares={"count":0},reactions={"summary":{"total_count":8}},
                 shared_post={"id":"not-exported-id","author":"not-exported-name"},
                 categories=["user/-/state/com.google/like"],arbitrary_private_key=123)
        y=item(2)
        y.update(share_count=True,reactions={"count":"9"},original_post_id=None)
        z=item(3)
        z.update(summary={"content":"<p>Some public editorial content which is sufficiently long for a source record.</p>",
                          "shares":{"count":5}})
        def request(path,**kw):
            if path.endswith("subscription/list"):return feeds()
            return {"items":[x,y,z,x,{"id":"invalid","shares":999}]}
        _,stats=daily.collect_live("fake",NOW,self.db,"100",request,lambda t:None)
        report=stats["facebook_metadata_field_audit"]
        self.assertEqual(report["inspected_items"],3)
        self.assertEqual(report["items_with_candidate_shape"],{"share_count":1,"reaction_count":1,"repost_reference":1})
        self.assertEqual(report["fields"]["shares.count"],{"present":1,"plausible_shape":1})
        self.assertEqual(report["fields"]["share_count"],{"present":1,"plausible_shape":0})
        self.assertEqual(report["fields"]["reactions.count"],{"present":1,"plausible_shape":0})
        self.assertNotIn("categories",json.dumps(report))
        self.assertNotIn("arbitrary_private_key",json.dumps(report))
        self.assertNotIn("not-exported",json.dumps(report))
        self.assertNotIn("summary.shares.count",report["fields"])
        self.assertFalse(report["native_fields_verified"])
        self.assertFalse(report["individual_values_saved"])
        before=self.db.read_bytes()
        self.assertEqual(export(self.db,NOW)["providers"]["inoreader"]["facebook_metadata_field_audit"],report)
        self.assertEqual(before,self.db.read_bytes())
        self.assertIsNone(safe_report({**report,"fields":{"private":{"present":1,"plausible_shape":1}}}))
        self.assertIsNone(safe_report({**report,"inspected_items":True}))
        self.assertIsNone(safe_report({**report,"items_with_candidate_shape":{"share_count":3,"reaction_count":1,"repost_reference":1}}))
        self.assertEqual(safe_report(a.report())["inspected_items"],0)

    def test_optional_metadata_preserves_existing_analysis_inputs(self):
        from scripts import inoreader_native_metadata as native
        from inoreader_live_store import key
        a,b,c=item(1),item(2),item(3)
        a["canonical"]=[{"href":"https://www.facebook.com/editorialPage/posts/123"}]
        b["canonical"]=[{"href":"https://www.facebook.com/editorialPage/posts/456"}]
        a.update(shares={"count":0},reactions={"summary":{"total_count":9}},
                 shared_post={"url":b["canonical"][0]["href"]})
        c.update(share_count=6,shares={"count":7},likes=99,shared_post={"url":"https://www.facebook.com/groups/123/posts/999"})
        def request(path,**kw):
            return feeds() if path.endswith("subscription/list") else {"items":[a,b,c]}
        _,stats=daily.collect_live("fake",NOW,self.db,"100",request,lambda t:None)
        self.assertEqual(stats["inserted"],3)
        with sqlite3.connect(self.db) as cx:
            first=native.context(cx,"inoreader:"+key(a["id"]))
            target=native.context(cx,"inoreader:"+key(b["id"]))
            conflict=native.context(cx,"inoreader:"+key(c["id"]))
            self.assertEqual(first["reported_share_count"],0)
            self.assertEqual(first["reported_reaction_count"],9)
            self.assertEqual(first["reported_original_post_id"],target["source_post_id"])
            self.assertFalse(first["native_fields_verified"])
            self.assertEqual(first["source_post_id"],"inoreader:"+key(a["id"]))
            self.assertTrue(first["feed_key"])
            self.assertEqual(first["url"],a["canonical"][0]["href"])
            self.assertTrue(first["published_at"])
            self.assertTrue(first["first_collected_at"])
            self.assertTrue(first["provider_ingested_at"])
            self.assertEqual(first["content_kind"],"summary")
            self.assertGreater(first["original_length"],45)
            for record in (target,conflict):
                self.assertIsNone(record["reported_share_count"])
                self.assertIsNone(record["reported_reaction_count"])
                self.assertIsNone(record["reported_original_post_id"])
            self.assertEqual(cx.execute("SELECT count(*) FROM collected_posts WHERE source='FACEBOOK'").fetchone()[0],3)
        health=export(self.db,NOW)["providers"]["inoreader"]["post_metadata"]
        self.assertEqual(health["optional_field_coverage"],{"reported_share_count":1,"reported_reaction_count":1,"reported_original_post_id":1})
        self.assertEqual(health["base_field_coverage"]["original_length"],3)
        self.assertNotIn("editorialPage",json.dumps(health))
        # Next observation without metrics: still analyzed as a normal post,
        # retain previous actual snapshot and its timestamp, not a fictitious zero.
        for k in ("shares","reactions","shared_post"): del a[k]
        _,stats=daily.collect_live("fake",NOW+timedelta(hours=1),self.db,"101",request,lambda t:None)
        self.assertEqual(stats["existing"],3)
        with sqlite3.connect(self.db) as cx:
            after=native.context(cx,first["source_post_id"])
            self.assertEqual(after["reported_reaction_count"],9)
            self.assertEqual(after["reaction_count_observed_at"],first["reaction_count_observed_at"])

    def test_partial_resume_and_source_failure(self):
        calls=[]
        def endless(path,**kw):
            if path.endswith("subscription/list"):return feeds()
            c=parse_qs(urlsplit(path).query).get("c",["0"])[0]
            calls.append(c)
            return {"items":[item(int(c))],"continuation":str(int(c)+1)}
        _,r=daily.collect_live("fake",NOW,self.db,"100",endless,lambda t:None)
        self.assertEqual(r["inserted"],6)
        self.assertEqual(r["feeds_pending"],1)
        self.assertFalse(r["coverage_complete"])
        _,r=daily.collect_live("fake",NOW+timedelta(hours=12),self.db,"101",endless,lambda t:None)
        self.assertEqual(calls, list(map(str,range(12))))
        self.assertEqual(r["inserted"],6)
        def fail(path,**kw):
            if path.endswith("subscription/list"):return feeds()
            raise daily.ProbeError("TEST_API_ERROR")
        _,r=daily.collect_live("fake",NOW+timedelta(hours=13),self.db,"102",fail,lambda t:None)
        self.assertEqual(r["feeds_failed"],1)
        self.assertEqual(export(self.db,NOW)["providers"]["inoreader"]["stored_editorial_records"],12)
if __name__=="__main__":unittest.main()

