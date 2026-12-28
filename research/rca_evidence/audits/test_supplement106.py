from types import SimpleNamespace as NS
from unittest import TestCase

from cdea_supplement import Supplements, choose, resolved, scoped
from cdea_lifecycle import OnlineGapHistory
from test_lifecycle104 import REGISTRY, wire, evidence


class DirectChecks(TestCase):
    def setUp(self):
        self.info = dict(candidate_source="observed", competition_scope_key=["object", "scope"],
                         conditions={k:evidence() for k in "BMLX"},
                         next_check_obligations=["B"], next_checks=[wire("item")])
        self.gaps = OnlineGapHistory()
        self.ledger = NS(entries=[], steps=[], namespace="ns", gap_history=self.gaps,
                         evaluated=[(NS(identity="one"), self.info)])
        self.record(1)

    def record(self, step, tool="List", args=None, error=None):
        self.ledger.entries.append(dict(step=step, tool=tool, args=args or {}, error=error,
                                        status="error" if error else "observed"))
        self.ledger.steps.append(NS(action_input=args or {}, observation="item other"))
        self.gaps.observe(self.ledger, REGISTRY, supplemental=step < 0)

    def test_equivalent_observation_cancels(self):
        self.assertIsNotNone(choose(self.ledger, REGISTRY)[0])
        self.info["conditions"]["B"] = evidence("supported", [2])
        self.record(2, "Equivalent")
        self.assertIsNone(choose(self.ledger, REGISTRY)[0])

    def test_distinct_actions_abstain(self):
        self.info["next_checks"].append(wire("other"))
        self.record(2)
        self.assertEqual(choose(self.ledger, REGISTRY), (None, "ambiguous"))

    def test_shared_read_multiple_scopes_abstain(self):
        self.ledger.evaluated.append((NS(identity="two"), dict(self.info, competition_scope_key=["other"])))
        self.record(2)
        self.assertEqual(choose(self.ledger, REGISTRY), (None, "ambiguous"))

    def test_basis_and_arguments(self):
        for w in (wire("unseen"), wire(), dict(wire("item"), basis=99)):
            self.info["next_checks"] = [w]
            self.record(len(self.ledger.entries)+1)
            self.assertIsNone(choose(self.ledger, REGISTRY)[0])

    def test_failed_check_not_retried(self):
        self.record(-1, "Inspect", {"name":"item"}, "failure")
        self.record(2)
        self.assertIsNone(choose(self.ledger, REGISTRY)[0])
        self.assertTrue(all(r["status"] != "resolved" for r in self.gaps.snapshot()))

    def test_parent_order(self):
        self.record(-1)
        with self.assertRaises(ValueError):
            self.record(-1)
        with self.assertRaises(ValueError):
            self.record(1)
        self.record(3)
        with self.assertRaises(ValueError):
            self.record(-2)

    def test_closure_needs_scoped_proof(self):
        targets = choose(self.ledger, REGISTRY)[0]["targets"]
        self.info["conditions"]["B"] = evidence("refuted", negative=[-1])
        self.record(-1, "Inspect", {"name":"item"})
        view = self.gaps.snapshot()
        self.assertEqual(resolved(targets, view, -1)[0]["verdict"], "refuted")
        self.assertFalse(resolved(targets, view, 1))
        for attr in ("scope", "candidate", "axis"):
            self.assertFalse(resolved([dict(targets[0], **{attr:"other"})], view, -1))

    def test_wrong_object(self):
        args = dict(namespace="ns", name="item", resource_type="pods")
        self.assertFalse(scoped("DescribeResource", args, "Name: item\nNamespace: other"))
        self.assertFalse(scoped("GetResources", args, "NAME\nitem\nother"))

    def test_repeated_native_receipt_never_triggers(self):
        self.ledger.actions = [dict(delta=dict(kind="repeat"))]
        s = Supplements()
        acc = NS(ledger=self.ledger, registry=REGISTRY)
        last = NS(action_type="tool", step_id=1, error=None)
        s.after_native(acc, last, "", None)
        s.after_native(acc, last, "", None)
        self.assertEqual([r["reason"] for r in s.events], ["unchanged_native_receipt"])
        self.assertFalse(s.receipts)

    def test_non_tools_ignored(self):
        s = Supplements()
        for kind in ("submit", "internal", "invalid"):
            s.after_native(None, NS(action_type=kind), "", None)
        self.assertFalse(s.events)
        self.assertEqual(s.render(), "")
