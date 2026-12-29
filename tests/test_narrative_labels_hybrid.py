import hashlib
import sqlite3
import tempfile
import unittest
from pathlib import Path
import numpy as np
from analysis.narrative_store import NarrativeStore, digest
from analysis.narrative_labels import TopicModel, PROTOTYPES, choose_topic, label, source_texts, classify_corpus, add_group_coverage
from collections import Counter


def model():
    keys=sorted(PROTOTYPES)
    vectors={k:np.eye(len(keys),dtype=np.float32)[i] for i,k in enumerate(keys)}
    return TopicModel({k:[v,v] for k,v in vectors.items()}),vectors


class HybridLabels(unittest.TestCase):
    def test_vote(self):
        m,v=model()
        k='migration_policy'
        self.assertEqual(m.vote(v[k],[]),k)
        self.assertEqual(m.vote(v[k],[k]),k)
        self.assertIsNone(m.vote(v[k],['border_security']))
        self.assertIsNone(m.vote(v[k]+v['border_security'],[]))
        self.assertIsNone(m.vote(None,[k]))
        self.assertEqual(m.decide(v[k]+v['border_security'],[k]),(k,'rule_only'))
        with self.assertRaises(ValueError):
            m.vote([1,0],[])

    def test_consensus(self):
        key='migration_policy'
        self.assertEqual(choose_topic(Counter({key:1}),2),'uncategorized')
        self.assertEqual(choose_topic(Counter({key:2}),3),key)
        self.assertEqual(choose_topic(Counter({key:2}),4),key)
        self.assertEqual(choose_topic(Counter({key:2}),5),'uncategorized')
        self.assertEqual(choose_topic(Counter({key:2,'border_security':2}),4),'uncategorized')

    def test_source_scope(self):
        with tempfile.TemporaryDirectory() as d:
            p=Path(d)/'source.db'
            db=sqlite3.connect(p)
            db.execute('CREATE TABLE collected_posts(source,source_post_id,text,is_noise,is_operational)')
            db.executemany('INSERT INTO collected_posts VALUES(?,?,?,?,?)',[
                ('x','1','public text',0,0),('x','2','excluded text',0,1),
                ('x','3','unknown text',0,None),('x','4','conflicting text',0,0),
                ('x','4','conflicting text',0,1)])
            db.commit();db.close()
            before=hashlib.sha256(p.read_bytes()).digest()
            texts,eligible=source_texts(p,lambda x:x)
            self.assertEqual(eligible,{digest(['x','1']):digest('public text')})
            self.assertIn(digest('excluded text'),texts)
            self.assertEqual(before,hashlib.sha256(p.read_bytes()).digest())

    def test_integration_and_cache(self):
        m,v=model()
        with tempfile.TemporaryDirectory() as d:
            s=NarrativeStore(Path(d)/'state.db')
            algo='test-algo';scope=digest(['anchor-v1',algo])
            eligible={};texts={}
            try:
                with s.transaction():
                    s.db.execute('CREATE TABLE narrative_clusters(scope,cluster_id)')
                    s.db.execute('CREATE TABLE narrative_members(scope,cluster_id,post_key)')
                    for group in ('a','b','c'):
                        s.db.execute('INSERT INTO narrative_clusters VALUES(?,?)',(scope,group))
                    for i,(group,topic,allowed) in enumerate([
                        ('a','migration_policy',True),('a','migration_policy',True),
                        ('b','border_security',True),('b','migration_policy',False),
                        ('c','humanitarian_situation',True),('c','humanitarian_situation',True)]):
                        raw='synthetic public text '+str(i)
                        k,fp,_=s.upsert_post('x',str(i),raw,'2026-06-01T10:00:00+00:00','en')
                        s.mark_compared(k,algo);s.put_embedding(fp,'test-model',v[topic])
                        s.db.execute('INSERT INTO narrative_members VALUES(?,?,?)',(scope,group,k))
                        texts[fp]=raw
                        if allowed:eligible[k]=fp
                    k,fp,_=s.upsert_post('x','unclustered','extra ungrouped text','2026-06-01T10:00:00+00:00','en')
                    s.mark_compared(k,algo);s.put_embedding(fp,'test-model',v['migration_policy'])
                    texts[fp]='extra ungrouped text';eligible[k]=fp
                    eligible['absent']='missing'
                def lexical(t):
                    return {'topics':['border_security'] if t.endswith('2') else [],
                            'regions':[],'countries':[],'keywords':[]}
                memo,full=classify_corpus(s,texts,lexical,'legacy-key',eligible,'test-model',m)
                self.assertEqual(full['source_eligible_keys'],7)
                self.assertEqual(full['not_processed'],1)
                self.assertEqual(full['compatible_vector_posts'],6)
                self.assertEqual(full['classified'],6)
                self.assertEqual(full['categories'][-1]['records'],0)
                add_group_coverage(s,algo,eligible,memo,full)
                self.assertEqual(full['grouped_classified'],5)
                self.assertEqual(full['ungrouped_classified'],1)
                run=lambda: label(s,algo,texts,lexical,'hybrid-key',lexical_key='legacy-key',eligible=eligible,model_key='test-model',topic_model=m,corpus_memo=memo)
                result=run()
                self.assertEqual(result['clusters'],3)
                self.assertEqual(result['baseline_labeled_groups'],1)
                self.assertEqual(result['hybrid_labeled_groups'],2)
                self.assertEqual(result['eligible_grouped_posts'],5)
                self.assertEqual(result['compatible_vector_posts'],5)
                self.assertEqual(result['theme_vote_posts'],5)
                import json
                rows={k:json.loads(p) for k,p in s.db.execute('SELECT cluster_id,payload FROM narrative_labels')}
                self.assertEqual(rows['a']['topic'],'migration_policy')
                self.assertEqual(rows['b']['topic'],'uncategorized')
                self.assertEqual(rows['b']['counts']['topics'],{})
                self.assertEqual(rows['c']['topic'],'humanitarian_situation')
                self.assertEqual(rows['a']['posts'],2)
                self.assertEqual(rows['a']['counts']['platforms'],{'x':2})
                self.assertNotIn('synthetic public text',json.dumps(result))
                self.assertEqual(run()['cache_hits'],6)
                self.assertEqual(s.db.execute('SELECT count(*) FROM classification_cache').fetchone()[0],7)
            finally:s.close()


if __name__=='__main__':unittest.main()
