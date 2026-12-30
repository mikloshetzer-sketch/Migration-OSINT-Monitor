import copy
import io
import json
import math
import os
import sqlite3
import unittest
from types import SimpleNamespace
from unittest.mock import patch
from analysis.narrative_ai_context import (
    evidence, enrich, semantic_profile, group_focus, allowed_decisions, validate,
    FocusModel, FOCUS_EXAMPLES, model_batch, BATCH, BACKFILL_CALLS,
)

def row(i=1,topic="migration_policy",keywords=None,posts=10):
    return {"narrative_id":str(i),"posts":posts,"first_cross_platform_seconds":10,
            "label":{"topic":topic,"region":"UNKNOWN","counts":{"topics":{topic:posts},
            "keywords":keywords if keywords is not None else {"deportation":7,"deportations":6,"unknown sensitive text":10}}}}
def semantic(topic="migration_policy",focus="return_policy"):
    return {"state":"consensus","topic":topic,"focus_state":"consensus","focus_topic":focus}
def fake(batch):
    assert all(set(e)=={"topic","size","topic_votes","cue_counts","semantic_state","semantic_topic","focus_state","focus_topic"} for e in batch)
    assert all("unknown sensitive text" not in repr(e) for e in batch)
    out=[]
    for i,e in enumerate(batch):
        status,focus=allowed_decisions(e)[0].split(":")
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
        self.assertEqual(group_focus(2,["return_policy","return_policy"]),{"focus_state":"consensus","focus_topic":"return_policy"})
        self.assertEqual(group_focus(4,["return_policy","return_policy"])["focus_state"],"weak")
        self.assertEqual(group_focus(2,["return_policy","asylum"])["focus_state"],"mixed")
    def test_vector_probe_and_contrast(self):
        import numpy as np
        keys=sorted(FOCUS_EXAMPLES)
        n=len(keys)+1
        axes=np.eye(n,dtype=np.float32)
        fm=FocusModel({k:[axes[i],axes[i]] for i,k in enumerate(keys)},[axes[-1]])
        index=keys.index("return_policy")
        self.assertEqual(fm.decide(axes[index]),"return_policy")
        self.assertIsNone(fm.decide(axes[-1]))
        self.assertIsNone(fm.decide(axes[index]+axes[-1]))
        self.assertIsNone(fm.decide(axes[0]+axes[1]))
    def test_existing_state_profile_integration(self):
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
            fm=SimpleNamespace(decide=lambda v:"return_policy")
            store=SimpleNamespace(db=db,get_embedding=lambda fp,key:[1,0])
            profiles=ai_semantic_profiles(store,"test",eligible,memo,fm,"model")
            self.assertEqual(profiles["a"],semantic())
            self.assertEqual(profiles["b"],{"state":"weak","topic":"none","focus_state":"weak","focus_topic":"none"})
        finally:db.close()
    def test_full_corpus_focus_includes_ungrouped_and_preserves_labels(self):
        from analysis.narrative_store import digest
        from analysis.narrative_labels import corpus_semantic_focus, PROTOTYPES, ai_semantic_profiles
        db=sqlite3.connect(":memory:")
        try:
            db.executescript("CREATE TABLE narrative_clusters(scope,cluster_id);CREATE TABLE narrative_members(scope,cluster_id,post_key);CREATE TABLE processed_posts(post_key,fingerprint);")
            scope=digest(["anchor-v1","test"])
            db.execute("INSERT INTO narrative_clusters VALUES(?,?)",(scope,"a"))
            db.executemany("INSERT INTO narrative_members VALUES(?,?,?)",[(scope,"a","p1"),(scope,"a","p2")])
            db.executemany("INSERT INTO processed_posts VALUES(?,?)",
                [("p1","f1"),("p2","f1"),("p3","f2"),("p4","f3"),("p5","f4"),("p6","stale"),("p7","f5")])
            eligible={"p1":"f1","p2":"f1","p3":"f2","p4":"f3","p5":"f4","p6":"changed"}
            memo={"f1":(True,"migration_policy","semantic_only",None),"f2":(True,None,"uncertain",None),
                  "f3":(True,"border_security","rule_only",None),"f4":(True,None,"uncertain",None),
                  "f5":(True,"migration_policy","semantic_only",None),"stale":(True,None,"uncertain",None)}
            called=[]
            def decide(v):
                called.append(v)
                return {"f1":"return_policy","f2":"asylum","f3":"asylum","f4":None}[v]
            fm=SimpleNamespace(decide=decide)
            store=SimpleNamespace(db=db,get_embedding=lambda fp,key:fp)
            cats=[{"id":k,"records":0,"grouped_records":0,"ungrouped_records":0} for k in sorted(PROTOTYPES)+["uncategorized"]]
            for c in cats:
                if c["id"]=="migration_policy":c.update(records=2,grouped_records=2)
                if c["id"]=="border_security":c.update(records=1,ungrouped_records=1)
                if c["id"]=="uncategorized":c.update(records=2,ungrouped_records=2)
            corpus={"compatible_vector_posts":5,"source_eligible_keys":6,"categories":cats}
            snapshot=copy.deepcopy(corpus)
            summary,cache=corpus_semantic_focus(store,"test",eligible,memo,"model",fm,corpus,7)
            self.assertEqual((summary["evaluated"],summary["with_focus"],summary["aligned"],summary["new_candidate"],summary["alternative"],summary["no_focus"]),(5,4,2,1,1,1))
            self.assertEqual((summary["grouped"],summary["ungrouped"],summary["ungrouped_with_focus"]),(2,3,2))
            self.assertEqual(len(called),4)
            self.assertEqual(corpus,snapshot)
            profiles=ai_semantic_profiles(store,"test",eligible,memo,fm,"model",cache)
            self.assertEqual(profiles["a"]["focus_topic"],"return_policy")
            self.assertEqual(len(called),4)
            self.assertNotIn("evaluated",corpus_semantic_focus(store,"test",eligible,memo,"model",None,corpus)[0])
            invalid={**corpus,"compatible_vector_posts":6}
            with self.assertRaises(ValueError):corpus_semantic_focus(store,"test",eligible,memo,"model",fm,invalid)
        finally:db.close()

    def test_allowed_decisions(self):
        self.assertFalse(validate(evidence(row()),"supported","return_policy"))
        self.assertTrue(validate(evidence(row(keywords={},posts=2),semantic()),"supported","return_policy"))
        self.assertTrue(validate(evidence(row(topic="uncategorized",keywords={},posts=2),semantic()),"candidate","return_policy"))
        self.assertFalse(validate(evidence(row(keywords={},posts=2),semantic("humanitarian_situation","return_policy")),"supported","return_policy"))
        self.assertFalse(validate(evidence(row(topic="human_smuggling",keywords={"germany":10})),"supported","smuggling_discourse"))
        self.assertEqual(allowed_decisions(evidence(row(topic="uncategorized",keywords={},posts=2))),["insufficient:none"])
    def test_full_scope_and_cache(self):
        rows=[row(),row(2),row(3,keywords={"germany":10}),row(4,topic="migration_routes"),row(5,topic="uncategorized",posts=2)]
        signals={"1":semantic(),"2":semantic(),"5":semantic()}
        data={"timelines":copy.deepcopy(rows),"unrelated":14}
        result=enrich(data,{},fake,semantic_profiles=signals)
        self.assertEqual((result["supported"],result["candidate"],result["insufficient"],result["outside_scope"]),(2,1,2,0))
        self.assertEqual((result["reviewed_groups"],result["profiles_total"],result["pending"]),(5,4,0))
        self.assertEqual(data["timelines"][0]["ai_context"]["evidence_basis"],"semantic_and_keyword")
        self.assertEqual({k:v for k,v in data["timelines"][0].items() if k!="ai_context"},rows[0])
        updated={"timelines":copy.deepcopy(rows)}
        result=enrich(updated,data,None,semantic_profiles=signals)
        self.assertEqual((result["reused"],result["pending"]),(5,0))
        result=enrich({"timelines":[row()]},data,None,semantic_profiles={})
        self.assertEqual(result["pending"],1)
    def test_per_profile_enum_schema(self):
        batch=[evidence(row(),semantic()),evidence(row(topic="uncategorized",keywords={},posts=2))]
        def response(req,timeout):
            body=json.loads(req.data)
            props=body["text"]["format"]["schema"]["properties"]
            self.assertIn("supported:return_policy",props["r0"]["enum"])
            self.assertEqual(props["r1"]["enum"],["insufficient:none"])
            self.assertNotIn("unknown sensitive text",str(body))
            vals={k:v["enum"][0] for k,v in props.items()}
            return io.BytesIO(json.dumps({"status":"completed","output":[{"type":"message","content":[{"type":"output_text","text":json.dumps(vals)}]}]}).encode())
        with patch.dict(os.environ,{"OPENAI_API_KEY":"test"}),patch("urllib.request.urlopen",response):
            ans=model_batch(batch)
        self.assertEqual([x["assessment"] for x in ans],["supported","insufficient"])
    def test_budget_and_failure(self):
        data={"timelines":[row(i,posts=10+i,keywords={"deportation":10+i}) for i in range(60)]}
        result=enrich(data,{},fake,max_calls=1)
        self.assertEqual((result["calls"],result["pending"]),(1,60-BATCH))
        bad={"timelines":[row()]}
        r=enrich(bad,{},lambda e:[{"index":0,"assessment":"supported","focus":"trafficking"}])
        self.assertEqual((r["invalid_responses"],r["api_errors"],r["pending"]),(1,0,1))
        self.assertNotIn("ai_context",bad["timelines"][0])
        def fail(_):raise TimeoutError()
        r=enrich(bad,{},fail)
        self.assertEqual((r["invalid_responses"],r["api_errors"],r["pending"]),(0,1,1))
        with self.assertRaises(ValueError):enrich({"timelines":[]},{},fake,max_calls=BACKFILL_CALLS+1)

if __name__=="__main__":
    unittest.main()

