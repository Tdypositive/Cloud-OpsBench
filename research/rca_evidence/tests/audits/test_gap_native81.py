"""Offline checks for the audit. No model SDK or benchmark data required at runtime."""
import unittest

from gap_native81_score import decisions, identity, quota_agreement, witness


class GapAudit(unittest.TestCase):
    def setUp(self):
        self.args = dict(namespace="demo", resource_type="resourcequota")
        self.offer = dict(request=1, reason="offer", packet=dict(refs=[0],
                          check=dict(tool="GetResources", arguments=self.args)))
        self.action = dict(step_id=2, action_type="tool", action_name="GetResources",
                           action_input=dict(self.args, resource_type="resourcequotas"))
        self.internal = dict(step_id=1, action_type="internal", action_name="SelectSymptom")

    def match(self, action):
        d = decisions([self.offer, dict(self.offer, reason="carry", request=2)],
                      [self.internal, action, dict(self.action, step_id=3)], identity)
        self.assertEqual(len(d), 1)
        self.assertEqual(d[0]["next"], 2)
        return d[0]["match"]

    def test_equivalent_kinds(self):
        self.assertEqual(self.match(self.action), "exact")

    def test_non_equivalent_arguments(self):
        for args, result in ((dict(self.args, namespace="elsewhere"), "different"),
                             (dict(self.args, output_wide=True), "same_target_other_arguments")):
            self.assertEqual(self.match(dict(self.action, action_input=args)), result)

    def test_submit_or_end(self):
        self.assertEqual(self.match(dict(step_id=2, action_type="submit")), "submit")
        self.assertEqual(decisions([self.offer], [], identity)[0]["match"], "end")

    def test_reuse_does_not_count_as_offer(self):
        item, = decisions([dict(self.offer, reason="reuse", packet=dict(refs=[0]))], [], identity)
        self.assertNotIn("match", item)

    def test_quota_requires_comparable_receipt(self):
        event = "FailedCreate exceeded quota: q, requested: requests.cpu=1, used: requests.cpu=2, limited: requests.cpu=2"
        current = "NAME AGE REQUEST LIMIT\nq 5m requests.cpu: 2/2"
        self.assertEqual(quota_agreement([event], current), "displayed_values_agree")
        self.assertEqual(quota_agreement([event], current.replace("2/2", "1/2")), "disagreement")
        self.assertEqual(quota_agreement([event], current.replace("q 5m", "r 5m")), "no_comparable_event")
        self.assertEqual(quota_agreement([], ""), "inventory_unknown")

    def test_failed_receipt_and_empty_backend(self):
        action = dict(observation="NAME ENDPOINTS AGE\nservice <none> 3m")
        entry = dict(tool="GetResources", args=dict(resource_type="ep"), status="observed")
        self.assertEqual(witness(action, entry, []), "empty_backend_row_only")
        self.assertIsNone(witness(dict(action, error="failed"), entry, []))
        self.assertIsNone(witness(action, dict(entry, status="failed"), []))
