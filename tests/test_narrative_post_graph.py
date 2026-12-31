import sqlite3,tempfile,unittest
from pathlib import Path
from analysis.narrative_store import digest
from analysis.narrative_post_graph import build,public_source
from analysis.narrative_post_quality import review, REVIEW_PROMPT

class PostGraph(unittest.TestCase):
    def test_graph_evidence_and_missing_metadata(self):
        with tempfile.TemporaryDirectory() as d:
            source=Path(d)/'posts.db'; state=Path(d)/'state.db'
            rows=[('x','1','Same text @account','https://x.com/a/status/1','2026-12-01T10:00:00Z',0,0),
                  ('x','2','Same text @account','https://x.com/b/status/2','2026-12-01T11:00:00Z',0,0),
                  ('reddit','3','Related text','https://reddit.com/a','2026-12-01T12:00:00Z',0,0),
                  ('telegram','4','No direct connection','https://t.me/a/4','2026-12-01T13:00:00Z',0,0),
                  ('x','5','Excluded','https://x.com/a/status/5','2026-12-01T13:00:00Z',0,1)]
            with sqlite3.connect(source) as db:
                db.execute('CREATE TABLE collected_posts(source,source_post_id,text,url,published_at,is_noise,is_operational)')
                db.executemany('INSERT INTO collected_posts VALUES(?,?,?,?,?,?,?)',rows)
                db.execute('ALTER TABLE collected_posts ADD COLUMN last_collected_at')
                db.execute("UPDATE collected_posts SET last_collected_at='2026-12-30T12:00:00Z'")
                db.execute('CREATE TABLE native_x_post_v1(source_post_id,retweet_count,quote_count,reply_count,like_count,impression_count)')
                db.execute("INSERT INTO native_x_post_v1 VALUES('1',3,0,NULL,5,NULL)")
                db.execute('CREATE TABLE native_x_reference_v1(source_post_id,relation_type,referenced_post_id)')
                db.execute("INSERT INTO native_x_reference_v1 VALUES('2','retweeted','1')")
            keys=[digest([r[0],r[1]]) for r in rows]
            members={k:digest(r[2]) for k,r in zip(keys,rows)}
            def pair(i,j,kind,score,algorithm='ok'):
                return (*sorted((keys[i],keys[j])),kind,score,algorithm)
            with sqlite3.connect(state) as db:
                db.execute('CREATE TABLE matched_pairs(left_key,right_key,kind,score,algorithm_key)')
                db.executemany('INSERT INTO matched_pairs VALUES(?,?,?,?,?)',[pair(0,1,'exact_text',1),pair(0,1,'semantic',.95),pair(1,2,'semantic',.9),pair(2,3,'semantic',.9,'old'),pair(0,4,'semantic',.9)])
            before=(source.read_bytes(),state.read_bytes())
            def model(prompt,items,max_output):
                if prompt==REVIEW_PROMPT:return {'groups':[{'claim_hu':'Azonos konkrét esemény állítása','members':[{'id':'P01','role':'report'},{'id':'P02','role':'report'},{'id':'P03','role':'report'}]}]}
                return {'translations':[{'id':i['id'],'hu':'tesztfordítás'} for i in items]}
            g=build(source,state,members,'ok',lambda x:x,quality_review=lambda n,e:review(n,e,call=model))
            self.assertEqual(g['eligible'],4)
            self.assertEqual(g['connected'],3)
            self.assertEqual(len(g['nodes']),4)
            self.assertEqual(g['nodes'][0]['source_label'],'@a')
            self.assertEqual(g['latest_collected_at'],'2026-12-30T12:00:00+00:00')
            self.assertEqual(g['metadata_eligible'],2)
            self.assertEqual(g['quality']['translations'],4)
            self.assertEqual(g['quality']['semantic_accepted'],1)
            self.assertEqual(g['nodes'][0]['translation_hu'],'tesztfordítás')
            self.assertEqual(g['edge_totals'],{'share':1,'exact':1,'semantic':1})
            self.assertEqual(g['edges'][0]['from'],'P01')
            self.assertEqual(g['edges'][0]['to'],'P02')
            self.assertEqual(g['nodes'][0]['metrics']['shares'],3)
            self.assertNotIn('replies',g['nodes'][0]['metrics'])
            self.assertNotIn('@account',str(g))
            self.assertNotIn('https://',str(g))
            self.assertEqual(before,(source.read_bytes(),state.read_bytes()))
    def test_public_sources(self):
        self.assertIsNone(public_source('telegram','https://t.me/c/123/4',''))
        self.assertIsNone(public_source('x','https://x.com/account/status/1','other'))
        self.assertIsNone(public_source('facebook','https://facebook.com/groups/123','private'))
if __name__=='__main__':unittest.main()

