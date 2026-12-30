import sqlite3,unittest,json
from datetime import datetime,timezone,timedelta
from analysis import mastodon_native_metadata as m
NOW=datetime(2026,12,30,18,tzinfo=timezone.utc)
def url(host,sid):return f"https://{host}/@example/{sid}"
def entity(host,sid,**kw):
    return {"id":sid,"url":url(host,sid),"visibility":"public",**kw}
class MetadataTest(unittest.TestCase):
    def setUp(self):
        self.db=sqlite3.connect(":memory:")
        self.db.execute("""CREATE TABLE collected_posts(source,source_post_id,url,last_collected_at,is_noise,is_operational)""")
    def tearDown(self):self.db.close()
    def insert(self,host,sid,**kw):
        self.db.execute("INSERT INTO collected_posts VALUES('MASTODON',?,?,?,0,?)",("mastodon_"+sid,url(host,sid),NOW.isoformat(),kw.get("operational",0)))
    def test_identity_validation(self):
        self.assertEqual(m.status_key(url("mastodon.social","12")),("mastodon.social","12"))
        for bad in ["https://unknown.example/@x/12","https://mastodon.social.evil.test/@x/12","https://mastodon.social:444/@x/12","https://mastodon.social/@x@remote/12","http://mastodon.social/@x/12","https://mastodon.social/@x/12?q=q"]:
            self.assertIsNone(m.status_key(bad))
        self.assertFalse(m.valid_status("mastodon.social","12",entity("mstdn.social","12")))
        self.assertFalse(m.valid_status("mastodon.social","12",entity("mastodon.social","12",visibility="private")))
    def test_live_pairs_snapshots_and_no_author_export(self):
        for sid in ("11001","11002","11003"):self.insert("mastodon.social",sid)
        self.insert("unknown.example","11004");self.insert("mastodon.social","11005",operational=1)
        def request(host,sid):
            if sid=="11001":return "ok",entity(host,sid,reblog=entity(host,"11002"),reblogs_count=0,favourites_count=7)
            if sid=="11002":return "ok",entity(host,sid,replies_count=2)
            return "ok",entity(host,sid,in_reply_to_id="11002",quotes_count=True)
        self.assertIsNone(m.summary(self.db))
        r=m.run(self.db,"1",NOW,request,lambda _:None)
        self.assertEqual(r["success"],3);self.assertEqual(r["unsupported_source_or_id"],1)
        s=m.summary(self.db);self.assertEqual(s["native_metadata_records"],3);self.assertEqual(s["public_metric_records"],2)
        self.assertEqual(s["relationships"]["boost"],{"links":1,"observed_posts":1,"target_in_corpus_links":1})
        self.assertEqual(s["relationships"]["reply"]["target_in_corpus_links"],1)
        self.assertNotIn("11001",json.dumps(s));self.assertNotIn("example",json.dumps(s))
        self.assertEqual(self.db.execute("SELECT reblogs_count,quotes_count FROM native_mastodon_post_v1 WHERE status_id='11001'").fetchone(),(0,None))
        self.assertEqual(m.run(self.db,"1",NOW,lambda *_:self.fail("repeat request"),lambda _:None),r)
        self.assertEqual(m.run(self.db,"2",NOW+timedelta(hours=1),lambda *_:self.fail("cooldown"),lambda _:None)["requests"],0)
        m.run(self.db,"3",NOW+timedelta(days=1,minutes=1),request,lambda _:None)
        self.assertEqual(m.summary(self.db)["relationships"]["boost"]["links"],1)
    def test_rate_limit_and_budget(self):
        for i in range(100,125):self.insert("mastodon.social",str(i))
        for i in range(200,225):self.insert("mstdn.social",str(i))
        def req(host,sid):
            return ("rate_limited",None) if host=="mastodon.social" else ("ok",entity(host,sid))
        r=m.run(self.db,"1",NOW,req,lambda _:None)
        self.assertEqual(r["requests"],21);self.assertEqual(r["rate_limited"],1);self.assertEqual(r["deferred"],29)
        self.assertEqual(r["success"],20)
if __name__=="__main__":unittest.main()
