"""Opposite, incomplete and conflicting controls for offline evidence delivery."""
from types import SimpleNamespace as NS
from unittest import TestCase
from unittest.mock import patch
import json

from discriminate90 import topology, capacity_bound
from placement_notice91 import comparison, notice, MARK, LIMIT
from replay91 import bind
from test_discriminate90 import setup_topology
from test_evidence88 import empty, append


def selector(**changes):
    r = dict(kind="selector", refs=[1], result="matches_disabled", matched=1, disabled=2,
             transition="toward_disabled", ordinary_taint_blockers=0,
             incident_order="unknown", strict_exclusion=False)
    return dict(r, **changes)


class Limits(TestCase):
    def test_both_relaxations(self):
        for nodes in (3, 5, 8):
            text = comparison(selector(), nodes)
            self.assertIn("admits 1 node", text["implication"])
            self.assertIn(f"admits {nodes-2} node", text["implication"])
            self.assertIn("only once", text["distinction"])
            self.assertIn("Other checks", text["unresolved"])

    def test_missing_or_opposite_direction(self):
        for v in ("unread", "toward_enabled", "multiple_receipts", None):
            self.assertIsNone(comparison(selector(transition=v), 4))

    def test_ordinary_taint_and_ambiguity(self):
        for delta in [dict(ordinary_taint_blockers=1), dict(disabled=0), dict(disabled=4),
                      dict(matched=0), dict(matched=2), dict(result="node_unverified")]:
            self.assertIsNone(comparison(selector(**delta), 4))

    def test_onset_and_exclusion(self):
        self.assertIsNone(comparison(selector(strict_exclusion=True), 4))
        self.assertIsNone(comparison(selector(incident_order="before"), 4))
        self.assertEqual(comparison(selector(conditional_order="after"), 4),
                         comparison(selector(conditional_order="before"), 4))

    def test_capacity_is_lower_bound(self):
        l, s, _ = setup_topology(True)
        r, _ = topology(l, s)
        text = comparison(r, 2)
        self.assertIn("at least 1", text["implication"])
        self.assertIn("may still contribute", text["unresolved"])
        self.assertIsNone(comparison(dict(r, desired=2), 2))
        self.assertIsNone(comparison(dict(r, shortfall_lower_bound=2), 2))

    def test_capacity_control_grid(self):
        for domains in range(1, 7):
            for demand in range(1, 8):
                for matches in (True, False):
                    labels = {"x": "a" if matches else "b"}
                    bound = capacity_bound(demand, labels, {"matchLabels":{"x":"a"}},
                                           [str(i) for i in range(domains)])
                    if not matches:
                        self.assertIsNone(bound)
                    else:
                        self.assertEqual(bound, max(0, demand-domains))

    def test_incomplete_or_moved_peer(self):
        l, s, describe = setup_topology()
        r, _ = topology(l, s)
        self.assertIsNone(comparison(r, 2))
        describe("pods","b","IP: 10.0.0.2\nNode: x\nStatus: Running\nLabels: group=p")
        r, _ = topology(l, s)
        self.assertIsNone(comparison(r, 2))

    def test_overlap_is_not_another_domain(self):
        l,s,_ = setup_topology()
        s["nodes"]["y"]["rack"] = "east"
        r,_ = topology(l,s)
        self.assertIn("All 1 captured", comparison(r,2)["observed"])

    def test_occupied_requires_all(self):
        l,s,describe = setup_topology()
        describe("pods","b","IP: 10.0.0.2\nNode: y\nStatus: Running\nLabels: group=p")
        r,_ = topology(l,s)
        self.assertIn("no conflict-free", comparison(r,2)["implication"])
        for delta in (dict(verified_disabled=0),dict(verified_remaining=0),dict(domains=3)):
            self.assertIsNone(comparison(dict(r,**delta),2))


class Delivery(TestCase):
    def setUp(self):
        self.l = empty()
        append(self.l, "GetAlerts", "observed")
        self.steps = [NS(**vars(s)) for s in self.l.steps]

    def send(self, existing="", sent=False, **changes):
        with patch("placement_notice91.evaluate_gap",return_value=(selector(**changes),None)), \
             patch("placement_notice91.scope",return_value={"p":(1,None),"nodes":list(range(4))}):
            return notice(self.l,self.steps,existing,sent,"conditional")

    def test_no_ranking_or_draft(self):
        packet = json.loads(self.send()[len(MARK):])
        self.assertEqual(set(packet), {"refs","pending_pod_step","observed","assume",
                                       "implication","distinction","unresolved","limit"})
        self.assertEqual(packet["limit"], LIMIT)

    def test_existing_guidance_or_duplicate(self):
        self.assertFalse(self.send(existing="check"))
        self.assertFalse(self.send(sent=True))

    def test_reject_error(self):
        self.l.entries[0]["error"] = "incomplete"
        self.assertFalse(self.send())

    def test_future_and_missing(self):
        for refs in ([], [1,2], [0,1], [1,1]):
            self.assertFalse(self.send(refs=refs))

    def test_internal_or_stale(self):
        self.steps.append(NS(step_id=2, action_type="internal"))
        self.assertFalse(self.send())
        self.steps[-1].action_type="tool"
        self.assertFalse(self.send())

    def test_changed_bytes(self):
        self.steps[0].observation = "different"
        self.assertFalse(self.send())

    def test_shift_and_reject_replacement(self):
        step = vars(self.steps[0])
        self.assertEqual(bind([step], [dict(step, step_id=4)]), {1:4})
        for change in [dict(action_name="other"), dict(action_input={"name":"other"}),
                       dict(error="failed"),dict(observation="other")]:
            with self.assertRaises(ValueError):
                bind([step], [dict(step, **change)])


class Compact(TestCase):
    def test_no_overclaim(self):
        from placement_notice91 import compact
        for delta in [dict(result="node_unverified"), dict(transition="toward_enabled"),
                      dict(ordinary_taint_blockers=1), dict(strict_exclusion=True)]:
            self.assertIsNone(compact(selector(**delta),4,1))
        self.assertIsNone(compact(selector(),4,2))
        msg=compact(selector(),4,1)
        for token in ("uncordoning admits 1", "selector admits 2", "may block", "Ages cannot", "once"):
            self.assertIn(token,msg["test"])
        self.assertIn("Trigger unknown",msg["limit"])

    def test_missing_peer_and_full(self):
        from placement_notice91 import compact
        l,s,describe=setup_topology()
        self.assertIsNone(compact(topology(l,s)[0],2,1))
        describe("pods","b","IP: 10.0.0.2\nNode: y\nStatus: Running\nLabels: group=p")
        msg=compact(topology(l,s)[0],2,1)
        self.assertIn("peers fixed",msg["test"])
        self.assertIn("all 2 domains",msg["test"])

    def test_not_every_missing_replica(self):
        from placement_notice91 import compact
        l,s,_=setup_topology(True)
        msg=compact(topology(l,s)[0],2,1)
        for token in ("at least 1","may still contribute","template","fixed"):
            self.assertIn(token,msg["test"])
