import copy
import unittest
from analysis.narrative_ai_context import (
    evidence, enrich, semantic_profile, BATCH, MAX_CALLS, BACKFILL_CALLS,
)

def row(i=1,topic="migration_policy",keywords=None,posts=10):
    return {"narrative_id":str(i),"posts":posts,"first_cross_platform_seconds":10,
            "label":{"topic":topic,"region":"UNKNOWN","counts":{"topics":{topic:posts},
            "keywords":keywords if keywords is not None else {"deportation":7,"deportations":6,"unknown sensitive text":10}}}}
def fake(batch):
    assert all(set(e)=={"topic","size","topic_votes","cue_counts","semantic_state","semantic_topic"} for e in batch)
    assert all("unknown sensitive text" not in repr(e) for e in batch)
    out=[]
    for i,e in enumerate(batch):
        status,focus="insufficient","none"
        if e["topic"]=="migration_policy" and "return_policy" in e["cue_counts"]:
            status,focus="supported","return_policy"
        elif e["semantic_state"]=="consensus":
            status="consistent" if e["semantic_topic"]==e["topic"] else "review"
        elif e["cue_counts"] or e["semantic_state"]=="mixed":
            status="review"
        out.append({"index":i,"assessment":status,"focus":focus})
    return out

class ContextTests(unittest.TestCase):
    def test_scope_and_overlap(self):
        self.assertEqual(evidence(row())["cue_counts"],{"return_policy":7})
        self.assertEqual(evidence(row(topic="migration_routes"))["cue_counts"],{})
        small=evidence(row(posts=4))
        self.assertEqual(small["size"],"2-4")
        self.assertEqual(small["topic_votes"],{})
        self.assertEqual(small["cue_counts"],{})
        self.assertEqual(evidence(row(keywords={"germany":10}))["cue_counts"],{})
    def test_semantic_profile(self):
        self.assertEqual(semantic_profile(2,[("migration_policy","corroborated"),("migration_policy","semantic_only")]),{"state":"consensus","topic":"migration_policy"})
        self.assertEqual(semantic_profile(2,[("migration_policy","rule_only")]*2)["state"],"unavailable")
        self.assertEqual(semantic_profile(5,[("migration_policy","semantic_only")]*2)["state"],"weak")
        self.assertEqual(semantic_profile(2,[("migration_policy","semantic_only"),("humanitarian_situation","semantic_only")])["state"],"mixed")
    def test_existing_state_profile_integration(self):
        import sqlite3
        from types import SimpleNamespace
        from analysis.narrative_store import digest
        from analysis.narrative_labels import ai_semantic_profiles
        db=sqlite3.connect(":memory:")
        try:
            db.executescript("CREATE TABLE narrative_clusters(scope,cluster_id);CREATE TABLE narrative_members(scope,cluster_id,post_key);CREATE TABLE processed_posts(post_key,fingerprint);")
            scope=digest(["anchor-v1","test"])
            db.executemany("INSERT INTO narrative_clusters VALUES(?,?)",[(scope,"a"),(scope,"b")])
            db.executemany("INSERT INTO narrative_members VALUES(?,?,?)",[(scope,"a","p1"),(scope,"a","p2"),(scope,"b","p3"),(scope,"b","p4")])
            db.executemany("INSERT INTO processed_posts VALUES(?,?)",[("p1","f1"),("p2","f2"),("p3","f3"),("p4","f4")])
            memo={k:(True,"migration_policy","semantic_only",None) for k in ["f1","f2","f3","f4"]}
            eligible={"p1":"f1","p2":"f2","p3":"f3","p4":"changed"}
            profiles=ai_semantic_profiles(SimpleNamespace(db=db),"test",eligible,memo)
            self.assertEqual(profiles,{"a":{"state":"consensus","topic":"migration_policy"},"b":{"state":"weak","topic":"none"}})
        finally:
            db.close()

    def test_full_scope_and_dedup(self):
        rows=[row(),row(2),row(3,keywords={"germany":10}),row(4,topic="migration_routes"),row(5,topic="uncategorized",posts=2)]
        data={"timelines":copy.deepcopy(rows),"unrelated":14}
        result=enrich(data,{},fake)
        self.assertEqual((result["supported"],result["insufficient"],result["outside_scope"]),(2,3,0))
        self.assertEqual(result["reviewed_groups"],5)
        self.assertEqual(result["profiles_total"],4)
        self.assertEqual(result["profiles_new"],4)
        self.assertEqual(result["calls"],1)
        self.assertEqual(result["pending"],0)
        self.assertIn("Deportálás",data["timelines"][0]["ai_context"]["title_hu"])
        self.assertEqual([{k:v for k,v in r.items() if k!="ai_context"} for r in data["timelines"]],rows)
        updated={"timelines":copy.deepcopy(rows)}
        result=enrich(updated,data,None)
        self.assertEqual(result["reused"],5)
        self.assertEqual(result["pending"],0)
        changed={"timelines":[row(keywords={"deportation":8})]}
        result=enrich(changed,data,None)
        self.assertEqual(result["pending"],1)
        self.assertNotIn("ai_context",changed["timelines"][0])
    def test_semantic_and_cache_invalidation(self):
        rows=[row(1,keywords={},posts=2),row(2,topic="uncategorized",keywords={},posts=2)]
        data={"timelines":copy.deepcopy(rows)}
        semantic={str(i):{"state":"consensus","topic":"migration_policy"} for i in [1,2]}
        summary=enrich(data,{},fake,semantic_profiles=semantic)
        self.assertEqual((summary["consistent"],summary["review"],summary["semantic_consensus_groups"]),(1,1,2))
        d={"timelines":copy.deepcopy(rows)}
        summary=enrich(d,data,None,semantic_profiles={"1":{"state":"mixed","topic":"none"},"2":semantic["2"]})
        self.assertEqual((summary["reused"],summary["pending"]),(1,1))
    def test_budget_and_failure(self):
        data={"timelines":[row(i,posts=10+i,keywords={"deportation":10+i}) for i in range(60)]}
        result=enrich(data,{},fake,max_calls=1)
        self.assertEqual(result["calls"],1)
        self.assertEqual(result["pending"],60-BATCH)
        bad={"timelines":[row()]}
        result=enrich(bad,{},lambda e:[{"index":0,"assessment":"supported","focus":"trafficking"}])
        self.assertEqual(result["errors"],1)
        self.assertEqual(result["pending"],1)
        self.assertNotIn("ai_context",bad["timelines"][0])
        with self.assertRaises(ValueError):enrich({"timelines":[]},{},fake,max_calls=BACKFILL_CALLS+1)
    def test_partial_invalid_and_missing_key(self):
        d={"timelines":[row(),row(2,keywords={})]}
        self.assertEqual(enrich(d,{},None)["pending"],2)
        def mixed(batch):
            result=fake(batch)
            for x,e in zip(result,batch):
                if not e["cue_counts"]:x.update(assessment="supported",focus="trafficking")
            return result
        r=enrich(d,{},mixed)
        self.assertEqual((r["supported"],r["pending"],r["errors"]),(1,1,1))

if __name__=="__main__":
    unittest.main()
