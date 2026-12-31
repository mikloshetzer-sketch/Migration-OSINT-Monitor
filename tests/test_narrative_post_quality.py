import unittest
from analysis.narrative_post_quality import review,REVIEW_PROMPT

class Quality(unittest.TestCase):
    def setUp(self):
        self.nodes=[{'id':i,'excerpt':t,'source_label':'private_test_label'} for i,t in [('P01','Ship rescue at port A on Monday, 20 people'),('P02','20 people rescued at port A Monday'),('P03','Religious obituary'),('P04','unrelated generic migration topic')]]
        self.edges=[{'from':'P01','to':'P02','kind':'semantic','score':.92},{'from':'P01','to':'P03','kind':'semantic','score':.99},{'from':'P02','to':'P04','kind':'semantic','score':.98},{'from':'P03','to':'P04','kind':'reply','score':None}]
    def test_strict_gate_and_translation(self):
        def fake(prompt,items,limit):
            self.assertTrue(all(set(i)=={'id','text'} for i in items))
            if prompt==REVIEW_PROMPT:return {'groups':[{'claim_hu':'Húsz ember mentése A kikötőnél hétfőn','members':['P01','P02']}]}
            return {'translations':[{'id':n['id'],'hu':'fordítás'} for n in items]}
        e,q=review(self.nodes,self.edges,fake)
        self.assertEqual(len(e),2)
        self.assertEqual(q['semantic_accepted'],1)
        self.assertEqual(q['semantic_not_accepted'],2)
        self.assertEqual(q['translations'],4)
        self.assertTrue(e[0]['reviewed'])
        self.assertEqual(e[1]['kind'],'reply')
    def test_fail_closed(self):
        e,q=review(self.nodes,self.edges,lambda *args:None)
        self.assertEqual([x['kind'] for x in e],['reply'])
        self.assertEqual(q['status'],'unavailable')
        self.assertEqual(q['translations'],0)
    def test_overlap_or_bad_ids_rejected(self):
        def fake(prompt,*args):
            return {'groups':[{'claim_hu':'Konkrét állítás A','members':['P01','P02']},{'claim_hu':'Konkrét állítás B','members':['P02','P03']},{'claim_hu':'Konkrét állítás C','members':['P01','UNKNOWN']}]} if prompt==REVIEW_PROMPT else {}
        e,q=review(self.nodes,self.edges,fake)
        self.assertEqual(q['semantic_accepted'],0)
        self.assertEqual(len(e),1)
if __name__=='__main__':unittest.main()
