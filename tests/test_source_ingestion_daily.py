import json
import sqlite3
import sys
import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"scripts"))
import inoreader_daily as daily
from analysis.source_ingestion_health import record,export

NOW=datetime(2026,12,30,12,tzinfo=timezone.utc)

def feed(i,folder="INOREADER_API_TEST",kind="facebook"):
    return {"id":f"feed/fb-{i}","feedType":kind,"categories":[{"label":folder}]}

def response(path,**kwargs):
    if path.endswith("subscription/list"):
        return {"subscriptions":[feed(i) for i in range(7)]+[feed(99,"another_folder")]}
    return {"items":[{"title":"Public migration policy", "summary":{"content":"<p>Public migration policy and international protection news.</p>"},"published":1798620000,"canonical":[{"href":"https://example.test/article"}],"crawlTimeMsec":"1798620000000"}]}

class SourceDailyTests(unittest.TestCase):
    def test_dynamic_folder_and_cap(self):
        rows=[feed(i) for i in range(22)]+[feed(0),feed(100,"private")]
        a,n=daily.choose_daily_feeds({"subscriptions":rows},NOW)
        self.assertEqual((len(a),n),(15,22))
        self.assertEqual(len(set(a)),15)
        self.assertNotIn("feed/fb-100",a)
        a2,n=daily.choose_daily_feeds({"subscriptions":[feed(i) for i in range(8)]},NOW)
        self.assertEqual((len(a2),n),(8,8))
        with self.assertRaises(daily.ProbeError):daily.choose_daily_feeds({"subscriptions":[feed(1,kind="rss")]},NOW)

    def test_refresh_rotates_before_use(self):
        saved=[]
        def req(*a,**kw):
            self.assertEqual(kw["form"]["grant_type"],"refresh_token")
            return {"scope":"read","access_token":"fake-access","refresh_token":"fake-new"}
        access=daily.token_refresh(req,"client","secret","old",saved.append)
        self.assertEqual(access,"fake-access")
        self.assertEqual(saved,["fake-new"])
        with self.assertRaises(daily.ProbeError):
            daily.token_refresh(lambda *a,**kw:{"scope":"read write","access_token":"a","refresh_token":"n"},"c","s","o",saved.append)
        def fail(_):raise daily.ProbeError("ROTATION_FAIL")
        with self.assertRaises(daily.ProbeError):daily.token_refresh(req,"c","s","o",fail)

    def test_collection_aggregate_no_raw(self):
        sample=daily.collect("fake",NOW,request=response)
        self.assertEqual(sample["sources_available"],7)
        self.assertEqual(sample["items_returned"],7)
        self.assertEqual(sample["status"],"OK")
        raw=json.dumps(sample)
        for value in ("example.test","feed/fb-","Public migration policy","fake"):
            self.assertNotIn(value,raw)
        self.assertFalse(sample["content_saved"])
        def empty(path,**kw):return response(path,**kw) if path.endswith("subscription/list") else {"items":[]}
        self.assertEqual(daily.collect("fake",NOW,request=empty)["status"],"EMPTY_SAMPLE")

    def test_persistent_receipts_and_readonly_export(self):
        sample=daily.collect("fake",NOW,request=response)
        with tempfile.TemporaryDirectory() as td:
            db=Path(td)/"test.db"
            with sqlite3.connect(db) as cx:
                cx.execute("CREATE TABLE collected_posts(source,source_post_id,text,url,published_at,first_collected_at,language)")
                cx.execute("INSERT INTO collected_posts VALUES('X','id','secret body','https://example.test',?,?, 'en')",(NOW.isoformat(),NOW.isoformat()))
                cx.execute("CREATE TABLE native_share_run_v1(run_id,platform,observations,native_original,native_repost,native_quote,native_reply,native_type_unknown,forwards_known,forwards_positive,forwards_sum)")
                cx.execute("INSERT INTO native_share_run_v1 VALUES(1,'X',4,1,1,0,0,2,0,0,0)")
                cx.execute("CREATE TABLE facebook_collection_snapshots(workflow_run_id,generated_at,status,rows_received,migration_keyword_matches,aggregate_json)")
                cx.execute("INSERT INTO facebook_collection_snapshots VALUES('1',?,'OK',8,3,'{}')",(NOW.isoformat(),))
            record(db,"1","inoreader","SUCCESS",sample,NOW)
            record(db,"1","inoreader","FAILED",now=NOW)
            record(db,"2","inoreader","FAILED",now=NOW.replace(hour=13))
            record(db,"2","facebook_apify","SUCCESS",now=NOW)
            before=db.read_bytes()
            r=export(db,NOW)
            self.assertEqual(before,db.read_bytes())
            self.assertEqual(r["providers"]["inoreader"]["latest_attempt"]["status"],"FAILED")
            self.assertEqual(r["providers"]["inoreader"]["last_saved_sample"]["sample"]["items_returned"],7)
            self.assertEqual(r["providers"]["facebook_apify"]["last_saved_sample"]["sample"]["items_returned"],8)
            self.assertEqual(r["stored_field_coverage"][0]["records"],1)
            self.assertEqual(r["native_share_latest_run"][0]["native_repost"],1)
            self.assertNotIn("secret body",json.dumps(r))
            self.assertNotIn("example.test",json.dumps(r))

if __name__=="__main__":unittest.main()
