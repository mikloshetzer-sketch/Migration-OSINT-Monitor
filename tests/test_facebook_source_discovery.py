import json
import tempfile
import unittest
from pathlib import Path
from scripts.facebook_source_discovery import build_registry, group_identity, main, KEYWORDS

KEYS = json.loads(KEYWORDS.read_text(encoding="utf-8"))["languages"]

def row(id="123", **kwargs):
    return {"groupId": id, "groupUrl": f"https://www.facebook.com/groups/{id}/",
            "groupName": "Immigration policy example", "query": "immigration policy", **kwargs}

class DiscoveryTests(unittest.TestCase):
    def test_duplicates_and_disabled(self):
        a,b = build_registry([[row()], [row()]], KEYS)
        self.assertEqual(b["unique_groups"], 1)
        self.assertEqual(b["duplicate_records"], 1)
        self.assertFalse(a["groups"][0]["enabled"])
        self.assertEqual(a["groups"][0]["public_access"], "unverified")

    def test_private_conflict(self):
        a,_ = build_registry([[row()], [row(privacyLabel="Private")]], KEYS)
        self.assertEqual(a["groups"][0]["review_status"], "excluded_access")

    def test_invalid_urls(self):
        for url in ["https://example.com/groups/123/", "https://facebook.com/groups/123/posts/4",
                    "https://facebook.com/groups/456/", "https://facebook.com@evil.example/groups/123/"]:
            r=row()
            r["groupUrl"]=url
            self.assertIsNone(group_identity(r))

    def test_sensitive_fields_discarded(self):
        r=row(user={"name":"Test person"}, descriptionSnippet="immigration sample private marker")
        a,b=build_registry([[r]], KEYS)
        self.assertNotIn("private marker", json.dumps(a))
        self.assertNotIn("Test person", json.dumps(a))
        self.assertNotIn("group_url", json.dumps(b))

    def test_non_object_and_schema(self):
        _,b=build_registry([[None]], KEYS)
        self.assertEqual(b["invalid_records"],1)
        with self.assertRaises(ValueError):
            build_registry([{"unexpected":True}],KEYS)

    def test_cli_and_no_overwrite(self):
        with tempfile.TemporaryDirectory() as d:
            p=Path(d)
            src=p/"in.json"
            out=p/"out.json"
            src.write_text(json.dumps([row()]),encoding="utf-8")
            self.assertEqual(main(["--input",str(src),"--summary",str(out)]),0)
            self.assertEqual(main(["--input",str(src),"--summary",str(out)]),1)
            self.assertEqual(json.loads(out.read_text())["unique_groups"],1)

    def test_noise_and_post_language(self):
        r=row()
        r["groupName"]="Birding example"
        r["query"]="миграционный кризис"
        a,b=build_registry([[r]],KEYS)
        self.assertEqual(a["groups"][0]["review_status"],"likely_irrelevant")
        self.assertEqual(b["query_language_counts"],{"ru":1})

if __name__ == "__main__":
    unittest.main()
