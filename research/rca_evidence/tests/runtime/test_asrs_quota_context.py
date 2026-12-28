"""Quota capture inventory must be independently corroborated, never attempt proof."""
import unittest
from types import SimpleNamespace

from asrs_quota_context import inventory, description, captured_quota_inventory


class QuotaContextTest(unittest.TestCase):
    def row(self, ref, tool, text, **kwargs):
        return SimpleNamespace(id=ref, tool=tool, text=text,
            arguments={"namespace":"demo","resource_type":"resourcequota",**kwargs})

    def capture(self, *rows):
        return captured_quota_inventory({r.id:r for r in rows}, "demo", {1,2}, 2)

    def list(self, text="NAME AGE REQUEST LIMIT\nq 10s requests.cpu: 1/2, requests.memory: 1Gi/2Gi limits.cpu: 1/3\n", **kwargs):
        return self.row(3,"GetResources",text,**kwargs)

    def detail(self, name="q", text=None, **kwargs):
        return self.row(4,"DescribeResource",text or (
            "Name: "+name+"\nNamespace: demo\nResource Used Hard\n--- --- ---\n"
            "requests.cpu 1 2\nrequests.memory 1Gi 2Gi\nlimits.cpu 1 3\n"),name=name,**kwargs)

    def test_cross_checked_dimensions_and_provenance(self):
        result=self.capture(self.list(),self.detail())
        self.assertEqual(result["state"],"cross_checked_displayed_inventory")
        self.assertEqual(result["dimensions"],["limits.cpu","requests.cpu","requests.memory"])
        self.assertEqual(result["refs"],[1,2,3,4])
        self.assertEqual(result["attempt_coverage"],"unverified")

    def test_missing_inventory_requires_scoped_read(self):
        result=self.capture()
        self.assertEqual(result["state"],"inventory_unavailable")
        self.assertEqual(result["next_checks"][0]["basis"],2)
        self.assertEqual(result["next_checks"][0]["tool"],"GetResources")

    def test_unfiltered_inventory_anchors_named_details(self):
        result=self.capture(self.list())
        self.assertEqual(result["state"],"details_required")
        self.assertEqual(result["next_checks"][0]["basis"],3)
        self.assertEqual(result["next_checks"][0]["arguments"]["name"],"q")
        self.assertEqual(self.capture(self.list(name="q"))["state"],"inventory_unavailable")

    def test_empty_or_malformed_inventory_never_excludes(self):
        for raw in ("","NAME AGE REQUEST LIMIT\n","NAME AGE REQUEST LIMIT\nq 2s requests.cpu: 1/2 partial",
                    "NAME AGE REQUEST LIMIT\nq 2s requests.cpu: 1/2 requests.cpu: 1/3"):
            self.assertIsNone(inventory(raw))
            self.assertEqual(self.capture(self.list(raw))["state"],"inventory_unverified_or_conflicting")

    def test_missing_dimension_or_unlisted_quota_blocks_witness(self):
        detail=self.detail(text="Name: q\nNamespace: demo\nResource Used Hard\nrequests.cpu 1 2\n")
        self.assertEqual(self.capture(self.list(),detail)["state"],"inventory_detail_disagreement")
        self.assertEqual(self.capture(self.list(),self.detail(name="other"))["state"],"inventory_detail_disagreement")

    def test_duplicate_inventory_conflict(self):
        other=self.row(5,"GetResources","NAME AGE REQUEST LIMIT\nq 10s pods: 1/2\n")
        self.assertEqual(self.capture(self.list(),other,self.detail())["state"],"inventory_unverified_or_conflicting")

    def test_detail_namespace_and_duplicate_rows(self):
        self.assertIsNone(description("Name: q\nNamespace: other\nResource Used Hard\npods 1 2","demo","q"))
        self.assertIsNone(description("Name: q\nNamespace: demo\nResource Used Hard\npods 1 2\npods 1 3","demo","q"))


if __name__ == "__main__":
    unittest.main()
