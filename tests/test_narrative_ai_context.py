import copy
import unittest
from analysis.narrative_ai_context import evidence, enrich, BATCH, MAX_CALLS

def row(i=1,topic="migration_policy",keywords=None,posts=10):
    return {"narrative_id":str(i),"posts":posts,"first_cross_platform_seconds":10,
            "label":{"topic":topic,"region":"UNKNOWN","counts":{"topics":{topic:posts},
            "keywords":keywords if keywords is not None else {"deportation":7,"deportations":6,"unknown sensitive text":10}}}}
def fake(batch):
    assert all(set(e)=={"topic","posts","topic_votes","cue_counts"} for e in batch)
    assert all("unknown sensitive text" not in repr(e) for e in batch)
    return [{"index":i,"assessment":"supported","focus":"return_policy"} for i,e in enumerate(batch)]

class ContextTests(unittest.TestCase):
    def test_scope_and_overlap(self):
        self.assertEqual(evidence(row())["cue_counts"],{"return_policy":7})
        self.assertIsNone(evidence(row(topic="migration_routes")))
        self.assertIsNone(evidence(row(posts=4)))
        self.assertEqual(evidence(row(keywords={"germany":10}))["cue_counts"],{})
    def test_unchanged_and_cached(self):
        rows=[row(),row(2,keywords={"germany":10}),row(3,topic="migration_routes")]
        data={"timelines":copy.deepcopy(rows),"unrelated":14}
        result=enrich(data,{},fake)
        self.assertEqual((result["supported"],result["no_public_cue"],result["outside_scope"]),(1,1,1))
        self.assertEqual(result["calls"],1)
        self.assertIn("Deportálás",data["timelines"][0]["ai_context"]["title_hu"])
        stripped=[{k:v for k,v in r.items() if k!="ai_context"} for r in data["timelines"]]
        self.assertEqual(stripped,rows)
        updated={"timelines":copy.deepcopy(rows)}
        result=enrich(updated,data,None)
        self.assertEqual(result["reused"],1)
        self.assertEqual(result["pending"],0)
        changed={"timelines":[row(keywords={"deportation":8})]}
        result=enrich(changed,data,None)
        self.assertEqual(result["pending"],1)
        self.assertNotIn("ai_context",changed["timelines"][0])
    def test_budget_and_failure(self):
        data={"timelines":[row(i) for i in range(60)]}
        result=enrich(data,{},fake)
        self.assertEqual(result["calls"],MAX_CALLS)
        self.assertEqual(result["pending"],60-BATCH*MAX_CALLS)
        bad={"timelines":[row()]}
        result=enrich(bad,{},lambda e:[{"index":0,"assessment":"supported","focus":"trafficking"}])
        self.assertEqual(result["errors"],1)
        self.assertEqual(result["pending"],1)
        self.assertNotIn("ai_context",bad["timelines"][0])
    def test_review_and_no_key(self):
        d={"timelines":[row()]}
        self.assertEqual(enrich(d,{},None)["pending"],1)
        self.assertEqual(enrich(d,{},lambda e:[{"index":0,"assessment":"review","focus":"none"}])["review"],1)
        self.assertNotIn("title_hu",d["timelines"][0]["ai_context"])

if __name__=="__main__":
    unittest.main()
