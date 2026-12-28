import json,sqlite3,tempfile,unittest
from pathlib import Path
from analysis.narrative_language_quality import audit,Sample,clean,language

class LanguageAudit(unittest.TestCase):
    def test_read_only_and_aggregate(self):
        with tempfile.TemporaryDirectory() as td:
            p=Path(td)/'source.db'
            c=sqlite3.connect(p)
            c.execute('CREATE TABLE collected_posts(source,text,language,is_noise,is_operational)')
            t='The synthetic text describes a community library and a general public policy announcement. '
            rows=[('x',t+'sample '+chr(97+i),'en',0,0) for i in range(10)]
            rows += [('telegram',t+'different '+chr(97+i),None,0,0) for i in range(10)]
            rows += [('telegram',t+'sensitive case',None,0,1),('telegram',t+'noise',None,1,0),('reddit','abc',None,0,0),('telegram',t+'different a',None,0,0)]
            c.executemany('INSERT INTO collected_posts VALUES(?,?,?,?,?)',rows);c.commit();c.close()
            before=p.read_bytes()
            r=audit(p,lambda _:('en',.99),unknown_limit=10,known_limit=10)
            self.assertEqual(r['source_records'],24)
            by={x['platform']:x for x in r['platforms']}
            self.assertEqual(by['telegram']['unknown_text_sample']['sampled'],10)
            self.assertEqual(by['telegram']['unknown_text_sample']['accepted_language_counts']['en'],10)
            self.assertIsNone(by['reddit']['short_or_empty'])
            english=next(x for x in r['stored_language_reference'] if x['language']=='en')
            self.assertEqual(english['agreement_with_stored_code'],10)
            self.assertNotIn(t,json.dumps(r));self.assertEqual(before,p.read_bytes())
            self.assertFalse(r['database_writes'])
    def test_sample_and_coverage(self):
        a,b=Sample(5),Sample(5)
        for t in map(str,range(20)):a.add(t)
        for t in reversed(list(map(str,range(20)))):b.add(t)
        self.assertEqual(a.values(),b.values())
        self.assertEqual(language('en-US'),'en')
        self.assertIsNone(language('und'))
        self.assertEqual(clean('https://example.com/whatever @someone abc'),'')
if __name__=='__main__':unittest.main()
