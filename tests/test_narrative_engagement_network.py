import json
import sqlite3
import tempfile
import unittest
from pathlib import Path
from analysis.narrative_store import digest
from analysis.narrative_engagement_network import build

class NetworkTest(unittest.TestCase):
    def test_existing_groups_and_optional_metadata(self):
        with tempfile.TemporaryDirectory() as tmp:
            src,st=Path(tmp)/"source.db",Path(tmp)/"state.db"
            algo="example";scope=digest(["anchor-v1",algo])
            ids=[("X",str(i)) for i in range(1,7)]+[("REDDIT","historic"),("TELEGRAM","55:1"),("FACEBOOK","inoreader:example"),("MASTODON","mastodon_123"),("X","excluded")]
            with sqlite3.connect(src) as db:
                db.execute("CREATE TABLE collected_posts(source,source_post_id,url,published_at,is_noise,is_operational)")
                for i,(p,k) in enumerate(ids):
                    u="https://mastodon.social/@news/123" if p=="MASTODON" else "https://example.test/hidden"
                    db.execute("INSERT INTO collected_posts VALUES(?,?,?,?,?,?)",(p,k,u,"2026-12-30T10:00:00+00:00",0,int(k=="excluded")))
                db.execute("CREATE TABLE native_x_post_v1(source_post_id,retweet_count,quote_count,reply_count,like_count,impression_count)")
                for i in range(1,7):
                    db.execute("INSERT INTO native_x_post_v1 VALUES(?,?,?,?,?,?)",(str(i),i,0,2,3,None))
                db.execute("CREATE TABLE native_x_reference_v1(source_post_id,relation_type,referenced_post_id)")
                for i in range(2,7):db.execute("INSERT INTO native_x_reference_v1 VALUES(?,?,?)",(str(i),"retweeted","1"))
                db.execute("CREATE TABLE native_telegram_post_v1(source_post_id,views,forwards)")
                db.execute("INSERT INTO native_telegram_post_v1 VALUES('55:1',500,20)")
                db.execute("CREATE TABLE native_mastodon_post_v1(instance,status_id,source_post_id,reblogs_count,replies_count,favourites_count,quotes_count)")
                db.execute("INSERT INTO native_mastodon_post_v1 VALUES('mastodon.social','123','mastodon_123',1,2,3,4)")
            with sqlite3.connect(st) as db:
                db.execute("CREATE TABLE narrative_clusters(scope,cluster_id)")
                db.execute("CREATE TABLE narrative_members(scope,cluster_id,post_key)")
                db.executemany("INSERT INTO narrative_clusters VALUES(?,?)",[(scope,"a"),(scope,"b"),(scope,"c")])
                for p,k in ids:db.execute("INSERT INTO narrative_members VALUES(?,?,?)",(scope,"a",digest([p.lower(),k])))
                db.execute("INSERT INTO narrative_members VALUES(?,?,?)",(scope,"b",digest(["x","1"])))
                db.execute("INSERT INTO narrative_members VALUES(?,?,?)",(scope,"c",digest(["reddit","historic"])))
            t={"generated_at":"2026-12-30T11:00:00Z","timelines":[{"narrative_id":i,"label":{"topic":topic}} for i,topic in [("a","migration_policy"),("b","migration_policy"),("c","uncategorized")]]}
            old=(src.read_bytes(),st.read_bytes());r=build(src,st,t,algo)
            self.assertEqual(old,(src.read_bytes(),st.read_bytes()))
            x=r["topics"]["migration_policy"]
            self.assertEqual(x["posts"],10)
            self.assertEqual(x["metadata_posts"],8)
            self.assertEqual(x["platforms"]["x"]["metrics"]["shares"],{"observed_posts":6,"total":21})
            self.assertEqual(x["platforms"]["x"]["metrics"]["quotes"]["total"],0)
            self.assertEqual(x["platforms"]["x"]["references"]["share"]["within_scope_links"],5)
            self.assertEqual(x["platforms"]["reddit"]["posts"],1)
            self.assertEqual(x["platforms"]["reddit"]["metadata_posts"],0)
            self.assertIsNone(x["platforms"]["reddit"]["metrics"]["shares"]["total"])
            self.assertIsNone(x["platforms"]["telegram"]["metrics"]["shares"]["total"])
            self.assertNotIn("55:1",json.dumps(r))
            self.assertNotIn("inoreader:example",json.dumps(r))
            self.assertNotIn("https://",json.dumps(r))
            self.assertNotIn("uncategorized",r["topics"])
            self.assertEqual(r["classified"]["posts"],10)
            with self.assertRaises(ValueError):build(src,st,{**t,"timelines":t["timelines"][:1]},algo)

if __name__=="__main__":unittest.main()
