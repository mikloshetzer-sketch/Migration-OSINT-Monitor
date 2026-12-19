import unittest
from datetime import datetime, timezone
from unittest.mock import patch
from collectors.facebook_collector import (
    Apify, CollectorError, approved_groups, discovery_summary, group_url,
    post_summary, chosen_keywords, collect, report_metadata
)

class FakeAPI:
    def __init__(self, rows):
        self.rows = rows
        self.calls = []
    def run(self, actor_id, payload, cap, charge):
        self.calls.append((actor_id, payload, cap, charge))
        return "Dataset123"
    def read_rows(self, dataset, fields, limit):
        self.fields = fields
        self.limit = limit
        return self.rows

class TestFacebookCollector(unittest.TestCase):
    def test_group_urls_and_approval(self):
        self.assertEqual(group_url("https://m.facebook.com/groups/ABC/"), "https://www.facebook.com/groups/abc/")
        for bad in ["https://facebook.com.evil/groups/a", "https://facebook.com/groups/a/posts/1",
                    "https://facebook.com/groups/a/?x=1", "http://facebook.com/groups/a"]:
            with self.assertRaises(CollectorError):
                group_url(bad)
        self.assertEqual(len(approved_groups({"FACEBOOK_PUBLIC_GROUP_URLS":'["https://www.facebook.com/groups/a/","https://facebook.com/groups/a/"]'})), 1)
        with self.assertRaises(CollectorError):
            approved_groups({})
    def test_discovery_only_public_and_dedup(self):
        row = {"groupUrl":"https://facebook.com/groups/a/","privacy":"Public","query":"q"}
        rows = [row,row,dict(row,privacy="Private"),{"groupUrl":"https://facebook.com/groups/b/"}]
        out = discovery_summary(rows,{"en":"q"})
        self.assertEqual(out["unique_public_groups"],1)
        self.assertEqual(out["duplicate_rows"],1)
        self.assertEqual(out["nonpublic_or_unverified_rows"],2)
        self.assertEqual(out["auto_approved_groups"],0)
        self.assertNotIn("groupUrl",out)
    def test_post_aggregate_dedup_and_date(self):
        now=datetime(2026,12,17,tzinfo=timezone.utc)
        record={"legacyId":"001","text":"Immigration policy debate","time":"2026-12-16T00:00:00Z","user":{"name":"Synthetic"}}
        rows=[record,record,dict(record,legacyId="002",time="2025-01-01T00:00:00Z"),
              dict(record,legacyId="003",text="bird migration"),dict(record,legacyId="004",time=None)]
        result=post_summary(rows,now,detect=lambda _: "en")
        self.assertEqual(result["migration_keyword_matches"],1)
        self.assertEqual(result["duplicate_rows"],1)
        self.assertEqual(result["older_than_7_days"],1)
        self.assertEqual(result["invalid_rows"],1)
        self.assertEqual(result["unrelated_rows"],1)
        self.assertEqual(result["keyword_topic_hits"]["policy_legal"],1)
        self.assertNotIn("Synthetic",str(result))
        self.assertNotIn("Immigration policy debate",str(result))
    def test_collect_limits_and_field_minimization(self):
        a=FakeAPI([])
        result=collect("collect",a,{"FACEBOOK_TEST_GROUP_URL":"https://facebook.com/groups/a/"})
        self.assertEqual(result["approved_groups"],1)
        self.assertEqual(a.calls[0][2:],(10,"0.10"))
        self.assertEqual(a.fields,("legacyId","id","text","time","inputUrl","facebookUrl"))
        self.assertEqual(result["rows_received"],0)
    def test_source_quality_reconciles_with_global_dedup(self):
        import json
        now = datetime(2026,12,19,tzinfo=timezone.utc)
        groups = [group_url("https://facebook.com/groups/a/"), group_url("https://facebook.com/groups/b/"),
                  group_url("https://facebook.com/groups/c/")]
        base = {"legacyId":"synthetic-private-id","time":"2026-12-18T00:00:00Z",
                "text":"Immigration policy debate", "inputUrl":groups[0]}
        rows = [base, dict(base, inputUrl=groups[1]),
                dict(base, legacyId="2", inputUrl=groups[1], text=""),
                dict(base, legacyId="3", inputUrl=groups[2], facebookUrl=groups[0]),
                dict(base, legacyId="4", inputUrl="https://example.invalid/", text="Other news"),
                dict(base, legacyId="5", inputUrl=None, facebookUrl=groups[1], time=None),
                dict(base, legacyId="6", inputUrl=groups[0], time="2025-01-01T00:00:00Z"),
                None]
        out = post_summary(rows, now, detect=lambda _: "en", groups=groups)
        q = out["source_quality_diagnostic"]
        self.assertEqual(q["matched_rows"],5)
        self.assertEqual(q["unassigned"]["rows_received"],3)
        a,b,c = q["by_batch_position"]
        self.assertEqual(a["migration_keyword_matches"],1)
        self.assertEqual(b["duplicate_rows"],1)
        self.assertEqual(b["empty_text_rows"],1)
        self.assertEqual(b["invalid_rows"],1)
        self.assertEqual(c["rows_received"],0)
        self.assertIsNone(c["text_coverage_percent"])
        for k in ("rows_received","duplicate_rows","invalid_rows","older_than_7_days",
                  "empty_text_rows","unrelated_rows","migration_keyword_matches","usable_text_rows"):
            self.assertEqual(sum(r[k] for r in [a,b,c,q["unassigned"]]),out[k])
        encoded = json.dumps(out)
        for value in ("synthetic-private-id","Immigration policy debate","facebook.com","example.invalid"):
            self.assertNotIn(value, encoded)

    def test_missing_group_metadata_is_not_guessed(self):
        now = datetime(2026,12,19,tzinfo=timezone.utc)
        row = {"id":"1","text":"news","time":"2026-12-18T00:00:00Z"}
        result = post_summary([row],now,groups=[group_url("https://facebook.com/groups/a/")])
        q = result["source_quality_diagnostic"]
        self.assertEqual(q["matched_rows"],0)
        self.assertEqual(q["by_batch_position"][0]["rows_received"],0)
        self.assertEqual(q["unassigned"]["rows_received"],1)

    def test_empty_dataset_read_retry_without_actor(self):
        a=Apify("fake")
        with patch.object(a,"request",side_effect=[[],[],[{"id":"a"}]]) as request, patch("collectors.facebook_collector.time.sleep"):
            rows=a.read_rows("abcd",("id",),5)
        self.assertEqual(rows,[{"id":"a"}])
        self.assertEqual(request.call_count,3)
        self.assertTrue(all(call.args[0].startswith("datasets/") for call in request.call_args_list))
    def test_all_languages_separate_bounded_runs(self):
        a=FakeAPI([])
        out=collect("discover",a,{},language="all")
        self.assertEqual(len(a.calls),5)
        self.assertTrue(all(call[2:]==(5,"0.02") and len(call[1]["keywords"])==1 for call in a.calls))
        self.assertEqual(set(out["per_language_runs"]),{"en","ru","ar","fr","es"})
        self.assertEqual(out["rows_received"],0)

    def test_single_language_isolation(self):
        a=FakeAPI([])
        out=collect("discover",a,{},language="ru")
        self.assertEqual(len(a.calls),1)
        self.assertEqual(a.calls[0][1]["keywords"],["новости миграционной политики Европы"])
        self.assertEqual(set(out["per_language_runs"]),{"ru"})

    def test_alternate_policy_query_bounded(self):
        a=FakeAPI([])
        out=collect("discover",a,{},language="all",query_set="asylum")
        self.assertEqual(len(a.calls),5)
        self.assertEqual(out["query_set"],"asylum")
        self.assertEqual(a.calls[0][1]["keywords"],["European asylum news and debate"])
        self.assertTrue(all(call[2:]==(5,"0.02") for call in a.calls))

    def test_portable_report_metadata(self):
        now=datetime(2026,12,17,tzinfo=timezone.utc)
        r=report_metadata({"mode":"collect","rows_received":0},now)
        self.assertEqual(r["platform"],"facebook")
        self.assertEqual(r["collector_version"],"2.3")
        self.assertEqual(r["schema_version"],1)
        self.assertEqual(r["status"],"EMPTY")
        self.assertEqual(r["sample_window_days"],7)
        self.assertFalse(r["representative_sample"])
        self.assertEqual(r["generated_at"],now.isoformat())

    def test_shared_lexicon_languages_and_noise(self):
        now=datetime(2026,12,19,tzinfo=timezone.utc)
        texts=["Migrációs politika","Die Flüchtlinge","Displaced persons","I rifugiati",
               "Los migrantes","Les réfugiés","الهجرة","мигранты",
               "bird migration","data migration","Canary Islands border crossing",
               "The driver went home","Unrelated news"]
        rows=[{"id":str(i),"text":v,"time":"2026-12-18T00:00:00Z"} for i,v in enumerate(texts)]
        result=post_summary(rows,now,detect=lambda _: "other")
        self.assertEqual(result["migration_keyword_matches"],8)
        self.assertEqual(result["unrelated_rows"],5)
        self.assertEqual(result["classification_method"],"shared_migration_lexicon_v2")
        self.assertGreaterEqual(result["keyword_topic_hits"]["policy_legal"],1)
        self.assertNotIn("Migrációs politika",str(result))

    def test_all_shared_language_lists_are_enabled(self):
        import json
        from collectors.facebook_collector import ROOT,load_shared_lexicon,lexical_norm
        langs=json.loads((ROOT/"config/keywords.json").read_text(encoding="utf-8"))["migration_by_language"]
        patterns,_=load_shared_lexicon()
        self.assertEqual(len(langs),21)
        for lang,terms in langs.items():
            with self.subTest(lang=lang):
                self.assertTrue(any(p.search(lexical_norm(terms[0])) for p in patterns))

    def test_shared_config_invalid_before_paid_run(self):
        a=FakeAPI([])
        with patch("collectors.facebook_collector.load_shared_lexicon",side_effect=CollectorError("invalid")):
            with self.assertRaises(CollectorError):
                collect("collect",a,{"FACEBOOK_TEST_GROUP_URL":"https://facebook.com/groups/a/"})
        self.assertEqual(a.calls,[])

    def test_partial_run_report(self):
        r=report_metadata({"mode":"discover","rows_received":5,
                           "per_language_runs":{"en":{"status":"OK"},"ru":{"status":"FAILED_OR_UNCERTAIN"}}})
        self.assertEqual(r["status"],"PARTIAL_OR_FAILED")
        self.assertIsNone(r["sample_window_days"])

    def test_five_config_languages(self):
        data={"languages":{k:[k+" query"] for k in ["en","ar","ru","fr","es"]}}
        self.assertEqual(len(chosen_keywords(data)),5)

if __name__=="__main__":
    unittest.main()









