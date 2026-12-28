"""Synthetic route discovery through the native acquisition and prompt paths."""
import sys
from itertools import permutations
import unittest
from types import SimpleNamespace as NS
from unittest.mock import patch

from pydantic import BaseModel

from asrs_bounded import graded_decide
from asrs_workload import PORT, SELECTOR
from cdea_manifest_route import discovery, discrepancy
from cdea_online_state import OnlineLedger
from cdea_prompt_context import render_cdea_context
from native_cdea_acquisition import NativeCDEA
from native_treatment import ChargedNativeTools
from test_cdea_placement_continuation import Describe, Manifest, DEP, RS, step, acquisition

CONFIG = """kind: Deployment
metadata: {namespace: example, name: sample}
spec:
  template:
    metadata: {labels: {app: sample}}
    spec:
      containers:
      - ports: [{name: rpc, containerPort: 7070}]
---
kind: Service
metadata: {namespace: example, name: sample}
spec:
  selector: {app: sample, track: old}
  ports: [{port: 80, targetPort: 7070}]
"""
SERVICE = """Name: sample
Namespace: example
Type: ClusterIP
Selector: app=sample,track=old
Port: rpc 80/TCP
TargetPort: 7070/TCP
Endpoints: <none>
"""
POD = """Name: sample-rs-p
Namespace: example
Labels: app=sample
Controlled By: ReplicaSet/sample-rs
Status: Running
Containers:
  api:
    Port: 7070/TCP
    Readiness: grpc <pod>:7070
Conditions:
  Ready True
  ContainersReady True
"""
PODS = "NAME READY STATUS RESTARTS AGE\nsample-rs-p 1/1 Running 0 2m"
SERVICES = "NAME TYPE CLUSTER-IP EXTERNAL-IP PORT(S) AGE\nsample ClusterIP 10.0.0.1 <none> 80/TCP 2m"


class ListResources(BaseModel):
    resource_type: str
    namespace: str
    name: str | None = None


NAMED = SERVICE.replace(",track=old", "").replace("7070/TCP", "remote/TCP")
TEMPLATE = CONFIG.replace(", track: old", "").replace("targetPort: 7070", "targetPort: remote")


WIDE = PODS.replace(" AGE", " AGE IP NODE") + " 10.2.0.3 worker-a"
LABELLED = PODS.replace(" AGE", " AGE LABELS") + " app=sample"


def fixture(config=CONFIG, services=SERVICES, pods=PODS, remaining=9, order="PSY",
            wide=WIDE, labelled=LABELLED, **overrides):
    ledger = OnlineLedger("example")
    inputs = {
        "B": ("GetResources", dict(namespace="example", resource_type="pods", output_wide=True), wide),
        "L": ("GetResources", dict(namespace="example", resource_type="pods", show_labels=True), labelled),
        "D": ("DescribeResource", dict(namespace="example", resource_type="services", name="sample"), NAMED),
        "E": ("GetResources", dict(namespace="example", resource_type="ep"),
              overrides.pop("endpoints", "NAME ENDPOINTS AGE\nsample <none> 2m")),
        "P": ("GetResources", dict(namespace="example", resource_type="pod"), pods),
        "S": ("GetResources", dict(namespace="example", resource_type="svc"), services),
        "Y": ("GetAppYAML", dict(app_name="sample"), config),
        "W": ("GetAppYAML", dict(app_name="second"), config.replace("sample", "second")),
        "F": ("GetResources", dict(namespace="foreign", resource_type="svc"), services),
        "X": ("GetResources", dict(namespace="example", resource_type="svc", name="sample"), services),
    }
    for ref, key in enumerate(order, 1):
        ledger.append(step(ref, *inputs[key]))
    returns = dict(services=overrides.pop("service_response", SERVICE), deployments=DEP, pods=overrides.pop("pods_response", POD), replicasets=RS) | overrides
    attempts = []
    def execute(tool, args):
        attempts.append(args.get("resource_type", tool))
        return dict(error=None, observation=returns[attempts[-1]])
    def append(l, tool, args, raw, error):
        l.append(step(-len(attempts), tool, args, raw, error))
    reg = {"GetResources":NS(args_schema=ListResources), "DescribeResource":NS(args_schema=Describe), "GetAppYAML":NS(args_schema=Manifest)}
    engine = NativeCDEA(ledger, ChargedNativeTools(NS(execute=execute), remaining), reg, None, {})
    return engine, attempts, patch.dict(sys.modules, {"shared_gap_loop":NS(append_observation=append)})


class TestRoute(unittest.TestCase):
    def test_endpoint_anchor_preserves_all_three_original_refs(self):
        for order in permutations("PEY"):
            e, calls, env = fixture(order=order)
            self.assertEqual(discovery(e.ledger, e.registry)[2], [1, 2, 3])
            self.assertFalse(e.ledger.state["H"])
            with env:
                acquisition(e)
            self.assertEqual(calls, ["services", "deployments", "pods", "replicasets"])
            self.assertEqual(e.records[0]["selected_basis"]["basis_refs"], [1, 2, 3])
            self.assertEqual(e.ledger.state["V"][SELECTOR+"@app/sample"]["L"], "supported")

    def test_missing_or_nonempty_endpoints_do_not_open_discovery(self):
        for data in ("peer <none> 1m", "sample 10.1.1.1:80 2m", "sample <none> ?",
                     "sample <none> 2m\nsample <none> 2m"):
            e, _, _ = fixture(order="PYE", endpoints="NAME ENDPOINTS AGE\n"+data)
            self.assertIsNone(discovery(e.ledger, e.registry))
        for order in ("PEEY", "PXEY", "PSEY", "PE", "EY"):
            e, _, _ = fixture(order=order, services=SERVICES.replace("sample", "other"))
            self.assertIsNone(discovery(e.ledger, e.registry))

    def test_endpoint_anchor_stops_when_details_disagree(self):
        for raw in (SERVICE.replace("<none>", "10.1.1.1:80"),
                    SERVICE.replace("track=old", "track=new"), SERVICE.replace("Endpoints:", "Other:")):
            e, calls, env = fixture(order="PEY", service_response=raw)
            with env:
                acquisition(e)
            self.assertEqual(calls, ["services"])
            self.assertFalse(any(v["M"] == "supported" for v in e.ledger.state["V"].values()))

    def test_endpoint_alone_cannot_resolve_ambiguous_or_aligned_templates(self):
        e, _, _ = fixture(order="PEY", config=CONFIG.replace(", track: old", ""))
        self.assertIsNone(discovery(e.ledger, e.registry))
        e, _, _ = fixture(order="YWPE", endpoints="NAME ENDPOINTS AGE\nsample <none> 1m\nsecond <none> 1m")
        self.assertIsNone(discovery(e.ledger, e.registry))

    def test_local_read_chain_enters_next_context(self):
        e, calls, env = fixture()
        self.assertFalse(e.ledger.state["H"])
        with env:
            acquisition(e)
            acquisition(e)
        self.assertEqual(calls, ["services", "deployments", "pods", "replicasets"])
        h = SELECTOR + "@app/sample"
        self.assertEqual(e.ledger.state["V"][h]["L"], "supported")
        prompt = render_cdea_context(e.ledger, e)
        self.assertIn(h, prompt)
        for i in range(1, 5):
            self.assertIn('"receipt":-' + str(i), prompt)
        self.assertFalse(discovery(e.ledger, e.registry))

    def test_template_is_not_a_binding(self):
        e, _, _ = fixture()
        self.assertEqual(discovery(e.ledger, e.registry)[2], [1, 2, 3])
        self.assertFalse(e.ledger.state["V"])
        self.assertIsNone(discovery(e.ledger, {}))

    def test_matching_or_ambiguous_templates(self):
        clean = CONFIG.replace(", track: old", "")
        for raw in (clean, CONFIG + "---\n" + CONFIG, CONFIG.replace("example", "elsewhere"),
                    CONFIG.replace("track: old", "app: other"), "bad: [", None):
            self.assertIsNone(discrepancy(raw, "example", "sample"))
        for change in ("rpc2", "7071", "7070, protocol: UDP"):
            self.assertIsNotNone(discrepancy(clean.replace("targetPort: 7070", "targetPort: " + change),
                                              "example", "sample"))

    def test_no_guess_from_partial_inventories_or_competition(self):
        for opts in (dict(pods=""), dict(services=SERVICES.replace("ClusterIP", "ExternalName")),
                     dict(services=SERVICES.replace("sample ", "sample-other "))):
            e, _, _ = fixture(**opts)
            self.assertIsNone(discovery(e.ledger, e.registry))
        for key in ("H", "conflicts", "conflicting_pods"):
            e, _, _ = fixture()
            e.ledger.state[key] = ["active"]
            self.assertIsNone(discovery(e.ledger, e.registry))

    def test_each_step_can_cancel_the_rest(self):
        for opts, n in [(dict(service_response="No resources found"), 1),
                        (dict(service_response=SERVICE.replace("track=old", "track=new")), 1),
                        (dict(service_response=SERVICE.replace("7070", "7373")), 1),
                        (dict(deployments=DEP.replace("sample-rs", "other-rs")), 2),
                        (dict(pods=PODS + "\nsample-rs-q 1/1 Running 0 2m"), 2),
                        (dict(pods_response=POD.replace("ReplicaSet/sample-rs", "ReplicaSet/other")), 3)]:
            e, calls, env = fixture(**opts)
            with env:
                acquisition(e)
            self.assertEqual(len(calls), n, opts)
            self.assertFalse(any(v["M"] == "supported" for v in e.ledger.state["V"].values()))

    def test_execution_cap_does_not_change_selection(self):
        e, calls, env = fixture(remaining=2)
        with env:
            acquisition(e)
        self.assertEqual(calls, ["services", "deployments"])
        self.assertEqual(e.records[-1]["status"], "execution_limit")
        self.assertIn("pods", e.records[-1]["decision"]["selected"])
        self.assertEqual(len(e.ledger.entries), 5)

    def test_any_last_required_input_reopens_the_same_binding(self):
        outcomes = []
        for order in permutations("PSY"):
            with self.subTest(order=order):
                e, calls, env = fixture(order=order)
                self.assertEqual(discovery(e.ledger, e.registry)[2], [1, 2, 3])
                with env:
                    acquisition(e)
                self.assertEqual(calls, ["services", "deployments", "pods", "replicasets"])
                self.assertEqual(e.ledger.state["V"][SELECTOR+"@app/sample"]["L"], "supported")
                self.assertEqual(e.records[0]["selected_basis"]["basis_refs"], [1, 2, 3])
                outcomes.append(e.ledger.state["V"])
        self.assertTrue(all(v == outcomes[0] for v in outcomes))

    def test_partial_repeat_and_unrelated_inputs_do_not_reactivate(self):
        for order in ("YS", "PY", "PS", "YPSF", "YPF", "YPX", "YPSX", "YYPS", "YPPS", "YSSP"):
            with self.subTest(order=order):
                e, _, _ = fixture(order=order)
                self.assertIsNone(discovery(e.ledger, e.registry))

    def test_delayed_inventory_does_not_choose_between_two_routes(self):
        services = SERVICES + "\nsecond ClusterIP 10.0.0.2 <none> 80/TCP 2m"
        for order in ("YWPS", "WYSP"):
            e, _, _ = fixture(services=services, order=order)
            self.assertIsNone(discovery(e.ledger, e.registry))

    def test_delayed_inventory_revalidates_the_original_manifest(self):
        e, calls, env = fixture(order="YPS", service_response=SERVICE.replace("track=old", "track=new"))
        with env:
            acquisition(e)
        self.assertEqual(calls, ["services"])
        self.assertFalse(e.ledger.state["V"])

    def test_fresh_named_detail_reuses_deployment_and_template(self):
        e, calls, env = fixture(order="PSD", GetAppYAML=TEMPLATE)
        with env:
            acquisition(e)
            acquisition(e)
        self.assertEqual(calls, ["deployments", "GetAppYAML", "pods", "replicasets"])
        self.assertEqual([r.get("prerequisite_receipt") for r in e.records[-2:]], [-2, -3])
        v = e.ledger.state["V"][PORT+"@app/sample"]
        self.assertEqual((v["B"], v["M"], v["L"]), ("supported", "supported", "unknown"))
        self.assertIn(PORT+"@app/sample", render_cdea_context(e.ledger, e))

    def test_named_route_requires_consistent_template_and_unique_pod(self):
        for opts in (dict(GetAppYAML=TEMPLATE.replace("remote", "rpc")),
                     dict(GetAppYAML=TEMPLATE.replace("remote", "another")),
                     dict(GetAppYAML=TEMPLATE.replace("example", "foreign")),
                     dict(GetAppYAML="No resources found"),
                     dict(GetAppYAML=TEMPLATE, pods=PODS+"\nsample-rs-q 1/1 Running 0 2m")):
            e, calls, env = fixture(order="PSD", **opts)
            with env:
                acquisition(e)
            self.assertEqual(calls, ["deployments", "GetAppYAML"])
            self.assertFalse(any(v["M"] == "supported" for v in e.ledger.state["V"].values()))


    def test_complementary_views_retain_all_sources_without_granting_linkage(self):
        for order in ("BLSD", "SLBD", "PSBLD"):
            with self.subTest(order=order):
                e, calls, env = fixture(order=order, GetAppYAML=TEMPLATE)
                with env:
                    acquisition(e)
                    acquisition(e)
                self.assertEqual(calls, ["deployments", "GetAppYAML", "pods", "replicasets"])
                refs = {i for i, k in enumerate(order, 1) if k != "S"} | {-1, -2}
                self.assertEqual(set(e.records[2]["selected_basis"]["basis_refs"]), refs)
                verdict = e.ledger.state["V"][PORT+"@app/sample"]
                self.assertEqual((verdict["B"], verdict["M"], verdict["L"]),
                                 ("supported", "supported", "unknown"))

    def test_mixed_views_decline_conflicts_incomplete_rows_and_duplicates(self):
        for changed in (LABELLED.replace("Running", "Pending"), LABELLED.replace("1/1", "0/1"),
                        LABELLED.replace("0 2m", "1 2m"), LABELLED.replace("2m", "3m"),
                        LABELLED.replace("rs-p", "rs-other"), LABELLED + "\n" + LABELLED.splitlines()[1],
                        LABELLED + "\nother 1/1 Running 0 2m app=other", LABELLED + "\npartial",
                        LABELLED.replace("app=sample", "app=sample,app=other"), "No resources found"):
            with self.subTest(response=changed):
                e, calls, env = fixture(order="BLSD", GetAppYAML=TEMPLATE, labelled=changed)
                with env:
                    acquisition(e)
                self.assertEqual(calls, ["deployments", "GetAppYAML"])
                self.assertFalse(e.ledger.state["H"])

    def test_mixed_views_never_substitute_for_ownership(self):
        e, calls, env = fixture(order="BLSD", GetAppYAML=TEMPLATE,
                                pods_response=POD.replace("ReplicaSet/sample-rs", "ReplicaSet/other"))
        with env:
            acquisition(e)
        self.assertEqual(calls, ["deployments", "GetAppYAML", "pods"])
        self.assertFalse(any(v["M"] == "supported" for v in e.ledger.state["V"].values()))

    def test_endpoint_snapshot_is_available_but_not_a_link_test(self):
        e, calls, env = fixture(order="BLSD", GetAppYAML=TEMPLATE)
        with env:
            acquisition(e)
        identity = PORT+"@app/sample"
        info = next(data for c, data in e.ledger.evaluated if c.identity == identity)
        self.assertEqual(info["read_goal_kind"], "context_only")
        self.assertEqual(info["next_check_obligations"], ["L"])
        from snapshot_read_plan import snapshot_read_plan
        branch, action = snapshot_read_plan(e.ledger.evaluated, identity, e.ledger,
                                            e.registry, set(), None, "cdea", multi_candidate=True)
        self.assertIsNotNone(action)
        row, = [x for x in branch["candidate_read_sets"] if x["candidate"] == identity]
        self.assertIn("L", row["unknown_local_conditions"])
        self.assertEqual(row["condition_targets"], [])
        plan, _ = e._plan()
        check, = plan[1]
        self.assertEqual(check.tool, "GetResources")
        self.assertEqual(check.arguments["resource_type"], "endpoints")
        self.assertTrue(check.evidence_refs)
        self.assertFalse(check.condition_groups or check.candidate_groups or check.decision_groups)
        self.assertFalse(e._material_recovery_checks([check]))

    def test_endpoint_snapshot_cannot_authorize_a_named_route_draft(self):
        for value, status in [("<none>", "explicit_empty"), ("10.0.0.2:7070", "not_explicitly_empty"),
                              ("malformed row", "unverified"), (None, "unverified")]:
            with self.subTest(status=status, value=value):
                e, _, env = fixture(order="BLSD", GetAppYAML=TEMPLATE)
                with env:
                    acquisition(e)
                ledger = e.ledger
                h = PORT+"@app/sample"
                before = ledger.state["V"][h].copy()
                raw = "NAME ENDPOINTS AGE\nsample " + value + " 2m" if value else "Error: unavailable"
                args = dict(resource_type="endpoints", namespace="example", name="sample")
                ledger.append(step(5, "GetResources", args, raw))
                info = next(data for c, data in ledger.evaluated if c.identity == h)
                self.assertEqual(info["named_route_endpoint_capture"]["state"], status)
                self.assertEqual(ledger.state["V"][h], before)
                self.assertEqual(before["L"], "unknown")
                self.assertFalse(info["next_checks"])
                probe = graded_decide(ledger.evaluated, proposed=h, format_valid=True, observable=True)
                self.assertEqual(probe["decision"], "abstain")
