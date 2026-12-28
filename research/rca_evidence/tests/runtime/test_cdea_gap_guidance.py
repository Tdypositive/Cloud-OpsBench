"""Synthetic inputs only. No provider, ground truth, score or budget-based ranking."""
from types import SimpleNamespace as NS
import unittest
from unittest.mock import patch

from pydantic import BaseModel
import cdea_gap_guidance as g
from cdea_observed_coverage import grounded_partition, displayed_agreement
from asrs_scheduling import CORDON_TAINT
from native_main_experiment import make_plan, frozen_cdea_policy


class Args(BaseModel):
    namespace: str
    resource_type: str


def wire(kind="endpoints", ns="space"):
    return dict(tool="GetResources", arguments=dict(namespace=ns, resource_type=kind),
                basis=1, supports="Positive evidence", challenges="Evidence remains missing")


def fixture():
    step = NS(action_input={}, observation="independent receipt")
    ledger = NS(namespace="space", state={}, evaluated=[], actions=[],
                entries=[dict(step=1, tool="Observe", args={}, status="observed")], steps=[step])
    return NS(ledger=ledger, registry={"GetResources": NS(args_schema=Args)}, records=[])


class GuidanceTest(unittest.TestCase):
    def test_standalone_only(self):
        base = dict(cohort_digest="", model="", temperature=0, qwen=False, settings={}, seed=0,
                    selected_arms=["native_cdea"], gap_guidance=True)
        for override in (dict(gap_guidance=1), dict(stateful_cdea=True), dict(quiet_placement=True),
                         dict(selected_arms=["native_baseline"]), dict(selected_arms=["native_cdea","native_asrs"])):
            with self.assertRaisesRegex(ValueError, "Gap guidance"):
                make_plan(None, [], **(base | override))
        self.assertEqual(frozen_cdea_policy(base, True), g.POLICY)
        self.assertIsNone(frozen_cdea_policy(base, False))

    def test_freeze_round_trip_and_legacy_default(self):
        import native_main_experiment as main
        options = dict(cohort_digest="abc", model="offline", temperature=0, qwen=False, seed=3,
                       selected_arms=["native_baseline","native_cdea"],
                       settings=dict(tools=8,models=8,diagnostic_tokens=300,review_tokens=300))
        with (patch.object(main, "revision", return_value="dev"),
              patch.object(main, "case_fingerprint", return_value={}),
              patch.object(main, "research_source_fingerprint", return_value={}),
              patch.object(main, "native_source_fingerprint", return_value={}),
              patch.object(main, "PROTOCOL") as protocol):
            protocol.read_bytes.return_value = b"offline"
            base = make_plan(None, ["x"], **options)
            self.assertNotIn("gap_guidance", base)
            self.assertEqual(base, make_plan(None, ["x"], gap_guidance=False, **options))
            plan = make_plan(None, ["x"], gap_guidance=True, **options)
            self.assertNotEqual(base["plan_id"], plan["plan_id"])
            self.assertEqual(main.verify_plan(None, plan), plan)
            with self.assertRaises(ValueError):
                main.verify_plan(None, dict(plan, gap_guidance=False))

    def test_rank_tie_provenance_and_permutation(self):
        a = fixture()
        def choose(*offers):
            with patch.object(g, "proposals", return_value=offers):
                return g.frontier(a.ledger, a.registry)
        for scope in ("alpha", "omega"):
            first = ("independent_state", (scope,), {1}, wire("objects"))
            second = ("service_impact", (scope,), {1}, wire())
            self.assertEqual(choose(first,second), choose(second,first))
            self.assertEqual(choose(first,first)[0][0]["goals"], ["independent_state"])
            self.assertEqual(choose(first,("independent_state", *second[1:]))[1], "unresolved_tie")
            self.assertFalse(choose(first,(first[0],("other",),{1},first[3]))[0])
            self.assertFalse(choose((first[0],(scope,),{7},wire()))[0])
            self.assertFalse(choose((first[0],(scope,),{1},wire(ns="elsewhere")))[0])
        a.ledger.state["conflicts"] = [1]
        self.assertEqual(choose(first), ([], "conflict"))

    def test_no_alias_retry_after_error(self):
        a = fixture()
        for kind, alias in (("endpoints","ep"), ("resourcequota","resourcequotas")):
            a.ledger.entries[1:] = [dict(step=2,tool="GetResources",status="error",args=wire(alias)["arguments"])]
            a.ledger.steps[1:] = [NS()]
            with patch.object(g, "proposals", return_value=[("local_link", ("x",), {1}, wire(kind))]):
                self.assertFalse(g.frontier(a.ledger, a.registry)[0])

    def test_retention_then_silence_and_tamper_detection(self):
        a = fixture()
        first = dict(step_id=1, action_type="tool", action_name="Observe", error=None, prompt="base")
        with patch.object(g, "proposals", return_value=[("local_link", ("x",), {1}, wire())]):
            block = g.advance(a, [NS(**first)])
        self.assertIn(g.MARKER, block)
        choice = dict(step_id=2, action_type="internal", action_name="SelectSymptom", error=None, prompt=block)
        self.assertEqual(g.advance(a, [NS(**choice)]), block)
        third = dict(choice, step_id=3)
        self.assertEqual(g.advance(a, [NS(**third)]), "")
        final = dict(step_id=4, prompt="")
        trace = dict(steps=[first, choice, third, final])
        g.verify(trace, a.ledger.entries, a.records)
        for invalid in ("", block+block, block[:-1]):
            third["prompt"] = invalid
            with self.assertRaises(ValueError):
                g.verify(trace, a.ledger.entries, a.records)
        third["prompt"] = block
        choice["error"] = "failed"
        with self.assertRaises(ValueError):
            g.verify(trace, a.ledger.entries, a.records)

    def test_no_repeat_on_unchanged_observations(self):
        a = fixture()
        with patch.object(g, "proposals", return_value=[("local_link", ("x",), {1}, wire())]):
            for i in (1, 2, 3):
                if i > 1:
                    a.ledger.entries.append(dict(a.ledger.entries[0], step=i))
                    a.ledger.steps.append(a.ledger.steps[0])
                self.assertEqual(bool(g.advance(a,[NS(step_id=i,action_type="tool",error=None)])), i==1)


class CoverageTest(unittest.TestCase):
    def test_exact_partition_or_unknown(self):
        raw = "Node-Selectors: <none>\nTolerations: <none>\n"
        for key in ("drain", "region"):
            nodes = [dict(name="one",status="Ready",taints=[CORDON_TAINT+":NoSchedule"],labels={}),
                     dict(name="two",status="Ready",taints=[key+"=restricted:NoSchedule"],labels={})]
            event = dict(nodes=2, restrictions=["1 node(s) were unschedulable",
                          "1 node(s) had untolerated taint {"+key+": restricted}"])
            def check(ns, text=raw, ev=event):
                return grounded_partition(dict(status="Pending",scheduler_events=[ev]),text,dict(nodes=ns,count=len(ns)))
            self.assertEqual(check(nodes),2)
            self.assertEqual(check(nodes[::-1]),2)
            self.assertIsNone(check(nodes,raw.replace("Tolerations: <none>", "Tolerations: "+key+":NoSchedule op=Exists")))
            self.assertIsNone(check(nodes,ev=dict(event, restrictions=event["restrictions"]+["unknown"])))
            for delta in (dict(status="NotReady"), dict(name="one"), dict(taints=["other=v:NoSchedule"]),
                          dict(taints=nodes[0]["taints"]+nodes[1]["taints"])):
                self.assertIsNone(check([nodes[0],dict(nodes[1],**delta)]))

    def test_inventory_agreement_requires_binding_and_values(self):
        for cause,dim in (("namespace_memory_quota_exceeded","requests.memory"),
                          ("namespace_pod_quota_exceeded","pods")):
            msg = f"exceeded quota: limit, requested: {dim}=2, used: {dim}=7, limited: {dim}=8"
            view = dict(shortfall=True,readout=dict(failed_create=[msg]))
            c = NS(identity=cause+"@namespace/space")
            info = dict(deployment="api", recorded_rejections=[{}],
                        quota_capture_context=dict(state="details_required", quota_names=["limit"]))
            w = dict(tool="DescribeResource",basis=3,arguments=dict(namespace="space",resource_type="resourcequota",name="limit"))
            def test(raw):
                return displayed_agreement(NS(namespace="space",raw=lambda _:raw),c,info,w)
            table = f"NAME AGE REQUEST LIMIT\nlimit 4m {dim}: 7/8"
            with patch("asrs_snapshot.creation_view", return_value=view):
                self.assertTrue(test(table))
                for bad in (table.replace("7/8","6/8"),table.replace("limit","other"),
                            table.replace(dim, "unknown"),table+", another: 4/5", "unavailable"):
                    self.assertFalse(test(bad))
                view["shortfall"] = False
                self.assertFalse(test(table))
