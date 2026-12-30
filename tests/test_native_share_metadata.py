import json,sqlite3,tempfile,unittest
from pathlib import Path
from database.native_share_metadata import create_native_share_schema,store_native_share_observation,native_share_values,summarize_x_native_posts
from analysis.native_share_metadata_audit import audit

class Metadata(unittest.TestCase):
 def test_types(self):
  p={'post_type':'REPOST','is_repost':True,'referenced_tweets':[{'type':'retweeted','id':'123'}]}
  self.assertEqual(native_share_values(p,'X'),(0,1,0,0,0,0,0,0));self.assertEqual(native_share_values({'post_type':'REPOST'},'X'),(0,0,0,0,1,0,0,0));self.assertEqual(native_share_values({'post_type':'ORIGINAL','referenced_tweets':[],'is_reply':False,'is_quote':False,'is_repost':False},'X'),(1,0,0,0,0,0,0,0));self.assertEqual(native_share_values({'public_metrics':{'forwards':0}},'TELEGRAM'),(0,0,0,0,0,1,0,0));self.assertEqual(native_share_values({'public_metrics':{'forwards':True}},'TELEGRAM'),(0,0,0,0,0,0,0,0));self.assertIsNone(native_share_values({},'REDDIT'))
 def test_old_db_and_aggregate_observations(self):
  with tempfile.TemporaryDirectory() as td:
   db=Path(td)/'source.db'
   with sqlite3.connect(db) as c:
    c.execute('CREATE TABLE collected_posts(source,text,source_post_id)');c.execute("INSERT INTO collected_posts VALUES ('X','unexported text','unexported ID')")
   first=audit(db);self.assertFalse(first['aggregate_share_table_present']);self.assertEqual(first['database_records'],1)
   with sqlite3.connect(db) as c:
    create_native_share_schema(c.execute);create_native_share_schema(c.execute)
    store_native_share_observation(c.execute,{'post_type':'REPOST','is_repost':True,'referenced_tweets':[{'type':'retweeted','id':'unexported ID'}]},'X',1)
    store_native_share_observation(c.execute,{},'X',1)
    store_native_share_observation(c.execute,{'public_metrics':{'forwards':2}},'TELEGRAM',1)
    store_native_share_observation(c.execute,{'public_metrics':{'forwards':0}},'TELEGRAM',1)
   before=db.read_bytes();data=audit(db);self.assertEqual(before,db.read_bytes());self.assertEqual(data['share_observation_totals']['X']['native_repost'],1);self.assertEqual(data['share_observation_totals']['X']['native_type_unknown'],1);self.assertEqual(data['share_observation_totals']['TELEGRAM']['forwards_known'],2);self.assertEqual(data['share_observation_totals']['TELEGRAM']['forwards_sum'],2);self.assertNotIn('unexported',json.dumps(data));self.assertEqual(data['database_records'],1)
 def test_native_x_links_metrics_and_aggregate(self):
  with tempfile.TemporaryDirectory() as td:
   db=Path(td)/'source.db'
   with sqlite3.connect(db) as c:
    c.execute("CREATE TABLE collected_posts(source TEXT,text TEXT,source_post_id TEXT, UNIQUE(source,source_post_id))")
    c.executemany("INSERT INTO collected_posts VALUES ('X',?,?)", [("private text","1234567890123456789"),("target text","2234567890123456789"),("historical","3234567890123456789")])
    create_native_share_schema(c.execute)
    create_native_share_schema(c.execute)
    post={"post_id":"1234567890123456789","referenced_tweets":[
      {"type":"retweeted","id":"2234567890123456789"},
      {"type":"retweeted","id":"2234567890123456789"},
      {"type":"quoted","id":"4234567890123456789"},
      {"type":"replied_to","id":"2234567890123456789"},
      {"type":"retweeted","id":"1234567890123456789"},
      {"type":"quoted","id":"not an id"},
      {"type":"invented","id":"3234567890123456789"}],
      "post_type":"REPOST","is_repost":True,
      "public_metrics":{"retweet_count":0,"quote_count":2,"reply_count":True,"like_count":8}}
    store_native_share_observation(c.execute,post,"X",10)
    store_native_share_observation(c.execute,post,"X",11)
    self.assertEqual(c.execute("SELECT COUNT(*) FROM native_x_reference_v1").fetchone()[0],3)
    self.assertEqual(c.execute("SELECT first_observed_run,last_observed_run FROM native_x_reference_v1 WHERE relation_type='retweeted'").fetchone(),(10,11))
    self.assertEqual(c.execute("SELECT retweet_count,quote_count,reply_count,like_count FROM native_x_post_v1").fetchone(),(0,2,None,8))
    # Missing metrics or references later are not zero and do not erase evidence.
    store_native_share_observation(c.execute,{"post_id":post["post_id"]},"X",12)
    self.assertEqual(c.execute("SELECT metrics_observed_run,last_observed_run,like_count FROM native_x_post_v1").fetchone(),(11,12,8))
    store_native_share_observation(c.execute,{"post_id":post["post_id"],"public_metrics":{"like_count":10}},"X",13)
    # Snapshot missing other counters -> NULL, not a stale value.
    self.assertEqual(c.execute("SELECT metrics_observed_run,like_count,quote_count FROM native_x_post_v1").fetchone(),(13,10,None))
    store_native_share_observation(c.execute,{"post_id":post["post_id"],"public_metrics":{"like_count":1}},"X",9)
    self.assertEqual(c.execute("SELECT metrics_observed_run,like_count,last_observed_run FROM native_x_post_v1").fetchone(),(13,10,13))
    store_native_share_observation(c.execute,{"post_id":"https://x.com/invalid","public_metrics":{"retweet_count":9}},"X",14)
    store_native_share_observation(c.execute,{"post_id":"2234567890123456789","public_metrics":{"retweet_count":4}},"X",14)
    summary=summarize_x_native_posts(c)
    self.assertEqual(summary["stored_x_records"],3);self.assertEqual(summary["native_metadata_records"],2)
    self.assertEqual(summary["posts_with_native_reference"],1)
    self.assertEqual(summary["relationships"]["retweeted"],{"links":1,"observed_posts":1,"target_in_corpus_links":1})
    self.assertEqual(summary["relationships"]["quoted"]["target_in_corpus_links"],0)
    self.assertEqual(summary["relationships"]["replied_to"]["links"],1)
    self.assertNotIn(post["post_id"],json.dumps(summary));self.assertNotIn("private text",json.dumps(summary))
   before=db.read_bytes(); report=audit(db);self.assertEqual(before,db.read_bytes())
   self.assertEqual(report["native_x_post_metadata"]["relationships"]["retweeted"]["links"],1)
   self.assertNotIn("1234567890123456789",json.dumps(report))
 def test_source_health_old_and_new_metadata(self):
  from analysis.source_ingestion_health import export
  with tempfile.TemporaryDirectory() as td:
   db=Path(td)/'source.db'
   with sqlite3.connect(db) as c:
    c.execute("CREATE TABLE collected_posts(source,source_post_id,text,url,published_at,first_collected_at,language)")
    c.execute("INSERT INTO collected_posts VALUES('X','123','test','https://example.test/a','2026-12-30','2026-12-30','en')")
   self.assertIsNone(export(db)["native_x_post_metadata"])
   with sqlite3.connect(db) as c:
    create_native_share_schema(c.execute)
    store_native_share_observation(c.execute,{"post_id":"123","referenced_tweets":[{"type":"retweeted","id":"456"}]},"X",1)
   before=db.read_bytes(); r=export(db);self.assertEqual(before,db.read_bytes())
   self.assertEqual(r["native_x_post_metadata"]["relationships"]["retweeted"]["links"],1)
   self.assertNotIn('"123"',json.dumps(r));self.assertNotIn('"456"',json.dumps(r))
if __name__=='__main__':unittest.main()


