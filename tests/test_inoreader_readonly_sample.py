import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"scripts"))
import inoreader_readonly_sample as m

def feed(n):
    return {"id":f"feed/synthetic-{n}","feedType":"facebook","categories":[{"label":m.FOLDER}]}

def item(n):
    return {"title":"Synthetic test", "summary":{"content":f"<p>Migration policy synthetic sample {n} "+("a"*110)+"</p>"},
            "published":1700000000,"canonical":[{"href":"https://example.com/synthetic"}],
            "crawlTimeMsec":"1700000000000"}

class Contract(unittest.TestCase):
    def test_exact_six(self):
        self.assertEqual(len(m.choose_feeds({"subscriptions":[feed(i) for i in range(6)]})),6)
        for n in (0,5,7):
            with self.assertRaises(m.ProbeError):
                m.choose_feeds({"subscriptions":[feed(i) for i in range(n)]})

    def test_non_facebook_rejected(self):
        f=[feed(i) for i in range(6)]
        f[0]["feedType"]="rss"
        with self.assertRaises(m.ProbeError):
            m.choose_feeds({"subscriptions":f})

    def test_full_sample(self):
        responses=[{"subscriptions":[feed(i) for i in range(6)]}]+[{"items":[item(i*10+j) for j in range(10)]} for i in range(6)]
        with patch.object(m,"request_json",side_effect=responses):
            result=m.collect("synthetic-token")
        self.assertEqual(result["items_returned"],60)
        self.assertEqual(result["nonempty_summary_text"],60)
        self.assertEqual(result["ingestion_timestamp_present"],60)
        self.assertEqual(result["public_policy_topic_sample"]["unique_usable_texts"],60)
        self.assertEqual(result["schema_version"],2)
        with tempfile.TemporaryDirectory() as d:
            target=Path(d)/"summary.json"
            m.write_summary(result,target)
            s=target.read_text()
            self.assertNotIn("synthetic-token",s)
            self.assertNotIn("example.com",s)
            self.assertNotIn("Synthetic test",s)
            self.assertEqual(json.loads(s)["items_returned"],60)

    def test_empty_feed_fails(self):
        responses=[{"subscriptions":[feed(i) for i in range(6)]}]+[{"items":[item(i)]} for i in range(5)]+[{"items":[]}]
        with patch.object(m,"request_json",side_effect=responses):
            with self.assertRaises(m.ProbeError):
                m.collect("synthetic-token")

if __name__=="__main__": unittest.main()
