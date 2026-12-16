"""Synthetic route discovery through the native acquisition and prompt paths."""
import sys
import unittest
from types import SimpleNamespace as NS
from unittest.mock import patch

from asrs_workload import SELECTOR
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


def fixture(config=CONFIG, services=SERVICES, pods=PODS, remaining=9, **overrides):
    ledger = OnlineLedger("example")
    for ref, kind, raw in [(1, "pod", pods), (2, "svc", services)]:
        ledger.append(step(ref, "GetResources", dict(namespace="example", resource_type=kind), raw))
    ledger.append(step(3, "GetAppYAML", dict(app_name="sample"), config))
    returns = dict(services=overrides.pop("service_response", SERVICE), deployments=DEP, pods=overrides.pop("pods_response", POD), replicasets=RS) | overrides
    attempts = []
    def execute(tool, args):
        attempts.append(args["resource_type"])
        return dict(error=None, observation=returns[attempts[-1]])
    def append(l, tool, args, raw, error):
        l.append(step(-len(attempts), tool, args, raw, error))
    reg = {"DescribeResource":NS(args_schema=Describe), "GetAppYAML":NS(args_schema=Manifest)}
    engine = NativeCDEA(ledger, ChargedNativeTools(NS(execute=execute), remaining), reg, None, {})
    return engine, attempts, patch.dict(sys.modules, {"shared_gap_loop":NS(append_observation=append)})


class TestRoute(unittest.TestCase):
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
