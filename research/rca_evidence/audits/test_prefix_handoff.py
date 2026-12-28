"""Controls for the offline priority and handoff comparison."""
from types import SimpleNamespace as NS
import unittest
from unittest.mock import patch

from prefix_handoff import focused_offer, controller, stages, pairs, evaluate, base_offer
from test_object_trajectory import grade, item
from test_prefix_creation import Schema


def candidate(offers, flags=("supported", "supported", "supported", "unknown")):
    c = NS(conditions={k:NS(value=v) for k,v in zip("BMLX", flags, strict=True)})
    return c, {"graded_competition_next_checks": offers}


class Handoff(unittest.TestCase):
    def setUp(self):
        self.offer = dict(tool="GetResources", arguments=dict(namespace="n", resource_type="services"),
                          basis=1, supports="A matching record is present.",
                          challenges="The inventory does not show a match.")
        self.ledger = NS(namespace="n", entries=[dict(step=1, tool="GetResources",
                         args={"namespace":"n","resource_type":"pods"}, status="observed")],
                         steps=[NS(action_input={}, observation="NAME READY")])
        self.reg = {"GetResources":NS(args_schema=Schema)}

    def focus(self, *rows):
        return focused_offer(rows, self.ledger, self.reg)

    def test_domain_independent(self):
        self.assertEqual(self.focus(candidate([self.offer]))["tool"], "GetResources")

    def test_ambiguous_candidate_or_split_batch(self):
        row = candidate([self.offer])
        self.assertIsNone(self.focus(row,row))
        self.assertIsNone(self.focus(candidate([self.offer,self.offer])))
        self.assertIsNone(self.focus(candidate([])))

    def test_required_support(self):
        for axis in range(4):
            flags = ["supported"]*3 + ["unknown"]
            flags[axis] = "conflict"
            self.assertIsNone(self.focus(candidate([self.offer],flags)))
        self.assertIsNone(self.focus(candidate([self.offer],["supported"]*4)))

    def test_missing_anchor_scope_or_repeat(self):
        for override in (dict(basis=12), dict(arguments=dict(namespace="other",resource_type="services")),
                         dict(arguments=self.ledger.entries[0]["args"])):
            self.assertIsNone(self.focus(candidate([dict(self.offer,**override)])))

    def test_dispatch_does_not_execute(self):
        with patch("prefix_handoff.NativeCDEA._plan",return_value=(None,0)):
            self.assertIsNone(base_offer(self.ledger,self.reg,NS(component=None),{}))

    def test_no_offer_yields(self):
        with patch("prefix_handoff.choose",return_value=(None,"no_offer")), \
                patch("prefix_handoff.observe") as read:
            self.assertEqual(controller(None,None),([], "no_offer"))
            read.assert_not_called()

    def test_foreign_plan_preserved(self):
        with patch("prefix_handoff.choose",return_value=(None,"other_DescribeResource/pods")), \
                patch("prefix_handoff.observe") as read:
            self.assertEqual(controller(None,None)[0],[])
            read.assert_not_called()

    def test_no_charge_without_read(self):
        walk = [dict(action="a")]
        result = dict(stages(dict(walk=walk, priority=[dict(preferred=False)],base=[])))
        self.assertEqual(result["base3"],walk)
        self.assertEqual(result["only_unique"],walk)
        self.assertEqual(len(result["priority3"]),2)
        self.assertEqual(result["original"],[])

    def test_compare_only_actual_pairs(self):
        score = dict(mc=.5,eoc=.5,complete=False,bml=True,strict=False,bounded=False,
                     rival_bml=False,reads=3)
        a = dict(base=["a"],priority=["b"],scores=dict(base1=score,priority1=dict(score,mc=1)))
        paired = pairs([a,dict(base=[],priority=["b"])],1)
        self.assertEqual(paired["n"],1)
        self.assertEqual(paired["mc"],dict(up=1,down=0))
        self.assertEqual(pairs([a],2)["n"],0)

    def test_local_evidence_is_not_global_exclusion(self):
        p = dict(item("app/x","m",True),bounded=True)
        p["flags"][-1] = "unknown"
        with patch("prefix_handoff.score",return_value=NS(milestone_coverage=1,
                   evidence_order_coverage=1, process_complete=True)):
            out = evaluate([p],[],None,grade)
            self.assertTrue(out["complete"] and out["bml"] and out["bounded"])
            self.assertFalse(out["strict"])


class Notice(unittest.TestCase):
    def setUp(self):
        from prefix_handoff import notice
        self.notice = notice
        self.new = dict(item("app/x","m",True),bounded=False)
        self.new["flags"][-1] = "unknown"
        self.draft = [item("app/y","m"), item("app/x","m")]

    def test_challenge_without_reordering(self):
        self.assertEqual(self.notice([], [self.new], self.draft)["rank"],2)
        self.assertEqual(self.draft[0]["fault_object"],"app/y")
        self.assertIsNone(self.notice([], [self.new], self.draft[:1])["rank"])

    def test_no_identical_or_old_candidate(self):
        self.assertIsNone(self.notice([], [self.new], self.draft[1:]))
        self.assertIsNone(self.notice([self.new], [self.new], self.draft))

    def test_conflict_or_rival_blocks(self):
        self.assertIsNone(self.notice([], [self.new,item("node/x","m",True)], self.draft))
        rival = item("node/x","m")
        rival["flags"][2] = "conflict"
        self.assertIsNone(self.notice([], [self.new,rival], self.draft))
        self.new["flags"][3] = "refuted"
        self.assertIsNone(self.notice([], [self.new], self.draft))

    def test_local_stricter(self):
        self.assertIsNone(self.notice([], [self.new], self.draft, require_local=True))
        self.new["bounded"] = True
        self.assertEqual(self.notice([], [self.new], self.draft, require_local=True)["rank"],2)


class Archive(unittest.TestCase):
    def test_metrics_reconstruct_from_trace_indices(self):
        import json
        from pathlib import Path
        from prefix_handoff import summarize, pairs
        path = Path(__file__).resolve().parents[1]/"experiments/results/PREFIX_HANDOFF.json"
        data = json.loads(path.read_text())
        rows = data["traces"]
        for row in rows:
            row["scores"] = {key:row["states"][i] for key,i in row["windows"].items()}
            expected = "base3" if "controller" in row["notice"] else "controller"
            self.assertEqual(row["scores"]["conditional"],row["scores"][expected])
            for arm in ("priority","base"):
                for h in (1,2,3):
                    self.assertEqual(row["scores"][arm+str(h)]["reads"],
                                     len(row["walk"]) + min(h,len(row[arm])))
        for key, value in data["selected"].items():
            self.assertEqual(summarize(rows,key),value)
        for h, value in data["paired"].items():
            self.assertEqual(pairs(rows,int(h)),value)
