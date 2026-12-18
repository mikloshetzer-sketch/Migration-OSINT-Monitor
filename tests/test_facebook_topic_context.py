import unittest
from analysis.export_facebook_topic_context import build_context
from test_facebook_dashboard_export import sample

class ContextTests(unittest.TestCase):
    def setUp(self):
        self.stamp = "2026-12-18T05:00:00+00:00"
        self.fb = dict(platform="facebook",schema_version=1,status="OK",latest=sample(self.stamp))
        self.reg = dict(generated_at=self.stamp,filter_cells_omitted_posts=4,filter_cells=[
            dict(date="2026-12-17",platform="x",topics=["migration_policy","migration_policy","border_security"],count=3),
            dict(date="2026-12-16",platform="reddit",topics=["humanitarian_situation"],count=2),
            dict(date="2026-11-01",platform="x",topics=["migration_policy"],count=10),
        ])
        self.nar = dict(generated_at=self.stamp,timelines=[
            dict(label=dict(topic="migration_policy"),daily_posts={"2026-12-16":2},narrative_id="private_not_exported"),
            dict(label=dict(topic="border_security"),daily_posts={"2026-11-01":2}),
        ])

    def test_related_aggregate_counts(self):
        d=build_context(self.fb,self.reg,self.nar)
        self.assertEqual(d["themes"][0]["other_platform_topic_posts"]["x"],3)
        self.assertEqual(d["themes"][0]["existing_narrative_clusters"],1)
        self.assertEqual(d["themes"][2]["existing_narrative_clusters"],0)
        self.assertFalse(d["narrative_identity_matched"])
        self.assertNotIn("private_not_exported",str(d))
        self.assertEqual(d["regional_export_omitted_cells_posts"],4)

    def test_no_data(self):
        self.fb.update(status="NO_DATA",latest=None)
        self.assertEqual(build_context(self.fb,self.reg,self.nar)["status"],"NO_DATA")

    def test_invalid_facebook_rejected(self):
        self.fb["latest"]["rows_received"]=99
        with self.assertRaises(ValueError):
            build_context(self.fb,self.reg,self.nar)

    def test_zero_not_absence(self):
        d=build_context(self.fb,self.reg,self.nar)
        self.assertEqual(d["other_platform_cell_posts"]["mastodon"],0)
        self.assertFalse(d["representative_sample"])
if __name__=="__main__": unittest.main()
