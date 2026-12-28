import copy,json,sqlite3,tempfile,unittest
from pathlib import Path
from analysis.narrative_language_summary import annotate
from analysis.narrative_store import digest
from analysis.bot_coordination import normalize

class Tests(unittest.TestCase):
    def test_existing_groups(self):
        with tempfile.TemporaryDirectory() as td:
            a=Path(td)/'source.db';b=Path(td)/'state.db'; alg='test';scope=digest(['anchor-v1',alg])
            s=sqlite3.connect(a);z=sqlite3.connect(b)
            s.execute('CREATE TABLE collected_posts(source,source_post_id,text,language,is_noise,is_operational)')
            z.executescript('CREATE TABLE narrative_members(scope,cluster_id,post_key);CREATE TABLE processed_posts(post_key,fingerprint,platform,language);')
            for g,n in [('large',12),('small',5)]:
                for i in range(n):
                    t='Synthetic text about a general library policy announcement with several sentences. '+g+str(i)
                    key=digest(['telegram',g+str(i)]);lang='en' if g=='large' and i==0 else None
                    s.execute('INSERT INTO collected_posts VALUES(?,?,?,?,?,?)',('telegram',g+str(i),t,lang,0,int(g=='large' and i==1)))
                    z.execute('INSERT INTO narrative_members VALUES(?,?,?)',(scope,g,key));z.execute('INSERT INTO processed_posts VALUES(?,?,?,?)',(key,digest(normalize(t if not(g=='large' and i==2) else 'stale')),'telegram',lang))
            s.commit();z.commit();s.close();z.close()
            before=(a.read_bytes(),b.read_bytes())
            report={'schema_version':'1.0','timelines':[{'narrative_id':'large','posts':12,'label':{'counts':{'languages':{'en':1,'unknown':11}}},'language_first_lag_seconds':{'en':1}},{'narrative_id':'small','posts':5,'label':{'counts':{'languages':{'unknown':5}}}}]}
            old=copy.deepcopy(report)
            out=annotate(a,b,alg,report,lambda t:('es',.99))
            self.assertEqual(out['language_estimate_summary']['accepted_estimates'],14)
            self.assertEqual(out['timelines'][0]['language_estimate']['counts'],{'es':9})
            self.assertNotIn('language_estimate',out['timelines'][1])
            self.assertEqual(out['timelines'][0]['label'],old['timelines'][0]['label'])
            self.assertEqual(out['timelines'][0]['language_first_lag_seconds'],{'en':1})
            self.assertEqual(before,(a.read_bytes(),b.read_bytes()))
            self.assertNotIn('Synthetic text',json.dumps(out))
            weak=annotate(a,b,alg,copy.deepcopy(old),lambda _:('en',.50))
            self.assertEqual(weak['language_estimate_summary']['accepted_estimates'],0)
            self.assertNotIn('language_estimate',weak['timelines'][0])
            with self.assertRaises(ValueError):annotate(a,b,'different',copy.deepcopy(old),lambda _:('en',.99))
if __name__=='__main__':unittest.main()
