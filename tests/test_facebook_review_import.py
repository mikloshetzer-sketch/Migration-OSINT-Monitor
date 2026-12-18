import unittest
from scripts.facebook_review_import import import_reviewed

class ReviewImportTests(unittest.TestCase):
    def setUp(self):
        self.row={"groupUrl":"https://facebook.com/groups/fixtured-public-media/",
                  "privacyLabel":"Public","groupName":"Synthetic","description":"No raw data"}
        self.decision={"export":1,"row":1,"source_type":"news_media",
                       "verified_public":True,"approved":True}
    def test_select_by_row_no_manual_url_copy(self):
        result=import_reviewed([[self.row]],[self.decision])
        self.assertEqual(len(result["sources"]),1)
        self.assertNotIn("Synthetic",str(result))
        self.assertNotIn("description",str(result))
    def test_no_auto_approvals(self):
        self.assertEqual(import_reviewed([[self.row]],[])["sources"],[])
    def test_private_conflict(self):
        with self.assertRaises(ValueError):
            import_reviewed([[self.row,dict(self.row,privacy="Private")]], [self.decision])
    def test_merge_and_dedup(self):
        prev=import_reviewed([[self.row]],[self.decision])["sources"]
        result=import_reviewed([[self.row]],[self.decision],prev)
        self.assertEqual(len(result["sources"]),1)
    def test_export_only_discussion(self):
        row = dict(self.row, detailsStatus="public_details")
        decision = dict(self.decision, source_type="public_policy_discussion", verified_public=False)
        result = import_reviewed([[row]], [decision])
        self.assertEqual(result["sources"][0]["public_access"], "public_in_export")
        for invalid in [self.row, dict(row, privacy="Private"), dict(row, privacyLabel=None)]:
            with self.assertRaises(ValueError):
                import_reviewed([[invalid]], [decision])
        with self.assertRaises(ValueError):
            import_reviewed([[row]], [dict(decision, source_type="news_media")])

    def test_unapproved_rejected(self):
        with self.assertRaises(ValueError):
            import_reviewed([[self.row]], [dict(self.decision,approved=False)])
if __name__=="__main__":
    unittest.main()
