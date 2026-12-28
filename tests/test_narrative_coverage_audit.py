import json,sqlite3,struct,tempfile,unittest
from datetime import datetime,timezone
from pathlib import Path
from analysis.narrative_coverage_audit import audit,MODEL,VERSIONS
from analysis.bot_coordination import normalize
from analysis.narrative_store import digest

class Coverage(unittest.TestCase):
 def test_counts_and_unchanged_files(self):
  with tempfile.TemporaryDirectory() as td:
   root=Path(td);source=root/'source.db'; state=root/'state.db';stamp='2026-12-01T10:00:00+00:00'; rev='a'*40
   (root/'model-revision.txt').write_text(rev)
   texts=['Example public library report discussing a new educational grant.','Example municipal budget announcement with a public funding package.','Example museum programme describing a public consultation campaign.','Another example public report with a different normalized text.']
   with sqlite3.connect(source) as c:
    c.execute('CREATE TABLE collected_posts(source,source_post_id,published_at,language,is_noise,is_operational,text)')
    c.executemany('INSERT INTO collected_posts VALUES(?,?,?,?,?,?,?)',[('X',str(i),stamp,'en' if i!=2 else 'und',0,0,t) for i,t in enumerate(texts)]+[('X','noise',stamp,'en',1,0,'not exported'),('TELEGRAM','excluded',stamp,'unknown',0,1,'not exported'),('REDDIT','short',stamp,None,0,0,'short')])
   mk=digest([MODEL,rev,'normalize-v18.2','unit-float32',*VERSIONS]);alg=digest(['exact-semantic-v1',mk,72,.85]);scope=digest(['anchor-v1',alg]);key=lambda i:digest(['x',str(i)]);fp=lambda i:digest(normalize(texts[i]))
   with sqlite3.connect(state) as c:
    c.executescript('CREATE TABLE processed_posts(post_key,fingerprint,published_at,language); CREATE TABLE semantic_embeddings(fingerprint,model_key,dimensions,vector); CREATE TABLE comparison_state(post_key,algorithm_key); CREATE TABLE narrative_members(scope,post_key); CREATE TABLE classification_cache(fingerprint);')
    c.executemany('INSERT INTO processed_posts VALUES(?,?,?,?)',[(key(0),fp(0),stamp,'en'),(key(1),'stale',stamp,'en'),(key(2),fp(2),stamp,'und')])
    c.executemany('INSERT INTO semantic_embeddings VALUES(?,?,?,?)',[(fp(0),mk,2,struct.pack('<ff',1.,0.)),(fp(1),mk,2,struct.pack('<ff',float('nan'),0.)),(fp(2),mk,2,struct.pack('<ff',1.,0.))]);c.executemany('INSERT INTO comparison_state VALUES(?,?)',[(key(0),alg),(key(2),alg)]);c.execute('INSERT INTO narrative_members VALUES(?,?)',(scope,key(0)));c.execute('INSERT INTO classification_cache VALUES(?)',(fp(0),))
   before=source.read_bytes(),state.read_bytes(); result=audit(source,state,datetime(2026,12,28,tzinfo=timezone.utc)); t=result['totals']
   self.assertEqual(t['records'],7);self.assertEqual(t['eligible'],4);self.assertEqual(t['compatible_valid_vector'],2);self.assertEqual(t['invalid_vector'],1);self.assertEqual(t['stale_fingerprint'],1);self.assertEqual(t['missing_processed'],1);self.assertEqual(t['current_group_member'],1);self.assertEqual(t['comparison_complete_ungrouped'],1);self.assertEqual(t['excluded_operational_or_unknown'],1);self.assertEqual(result['unique_texts_missing_compatible_valid_vectors'],2);self.assertEqual(before,(source.read_bytes(),state.read_bytes()));self.assertNotIn(texts[0],json.dumps(result));self.assertNotIn(key(0),json.dumps(result));self.assertNotIn(fp(0),json.dumps(result))
   missing=audit(source,root/'absent.db',datetime(2026,12,28,tzinfo=timezone.utc));self.assertFalse(missing['state']['state_available']);self.assertEqual(missing['totals']['missing_compatible_vector'],4)
if __name__=='__main__':unittest.main()
