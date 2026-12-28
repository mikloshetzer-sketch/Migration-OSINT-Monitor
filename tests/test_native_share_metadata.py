import json,sqlite3,tempfile,unittest
from pathlib import Path
from database.native_share_metadata import create_native_share_schema,store_native_share_observation,native_share_values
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
if __name__=='__main__':unittest.main()
