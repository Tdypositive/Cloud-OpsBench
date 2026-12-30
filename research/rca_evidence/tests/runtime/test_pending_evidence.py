"""Synthetic controls and development-only snapshot checks for the opt-in planner."""
from copy import deepcopy
from itertools import permutations
import json
from types import SimpleNamespace as NS
import unittest

from pydantic import BaseModel

from cdea_integrated import advance, decide, pending_decision, verify
from cdea_quiet_placement import PlacementLedger
from pending_evidence import PendingLedger
from snapshot120 import REG, main


def events():
    labels = {"role": "relay"}
    meta = {"namespace": "ns", "name": "relay"}
    container = {"env": [{"name": "DEST", "value": "sink:7101"}]}
    dep = dict(kind="Deployment", metadata=meta, spec=dict(selector=dict(matchLabels=labels),
               template=dict(metadata=dict(labels=labels), spec=dict(containers=[container]))))
    svc = dict(kind="Service", metadata=meta, spec=dict(selector=labels))
    return [
        ("GetErrorLogs", dict(namespace="ns", service_name="source"), "lookup relay on dns: no such host"),
        ("GetResources", dict(namespace="ns", resource_type="services"),
         "NAME TYPE CLUSTER-IP EXTERNAL-IP PORT(S) AGE\nrelay ClusterIP 10.0.0.1 <none> 80/TCP 2m\n"
         "sink ClusterIP 10.0.0.2 <none> 7100/TCP 2m"),
        ("GetAppYAML", dict(app_name="relay"), json.dumps(dep)+"\n---\n"+json.dumps(svc)),
    ]


def add(ledger, tool, args, raw, error=None, prompt=""):
    ledger.append(NS(action_type="tool", step_id=len(ledger.entries)+1, error=error, prompt=prompt,
                     action_name=tool, action_input=args, observation=raw))


def build(seq):
    ledger = PendingLedger("ns")
    for event in seq:
        add(ledger, *event)
    return ledger


def tree(child="sink"):
    return ("GetServiceDependencies", dict(service_name="source"),
            "[Service]: source\n[Upstream (Called By)]: upstream\n[Downstream (Calls)]:\n"
            "source\n└── relay\n    └── "+child)


class PendingTests(unittest.TestCase):
    def test_fresh_comparison_adds_one_optional_check(self):
        for seq in permutations(events()):
            ledger = build(seq)
            old, reason = decide(ledger, REG, address=True)
            self.assertEqual(reason, "reuse")
            before = deepcopy(ledger.state)
            rows, reason = pending_decision(ledger, REG)
            self.assertEqual(reason, "offer")
            packet, = rows
            self.assertEqual(packet["check"]["arguments"], {"service_name": "source"})
            self.assertEqual(packet["refs"], [1, 2, 3])
            self.assertEqual(packet["check"]["tool"], "GetServiceDependencies")
            self.assertTrue(all(packet[k] == v for k, v in old[0].items()))
            self.assertEqual(before, ledger.state)
            self.assertFalse(ledger.state["V"])

    def test_absence_or_cross_namespace(self):
        for pos in range(3):
            seq = events()
            self.assertFalse(build(seq[:pos]+seq[pos+1:]).state["pending"])
            seq[pos][1]["namespace"] = "elsewhere"
            self.assertFalse(build(seq).state["pending"])

    def test_retention_without_new_notice_and_retraction(self):
        ledger = build(events())
        add(ledger, "GetAlerts", {}, "No active metric anomalies detected at this time.")
        self.assertEqual(len(ledger.state["pending"]), 1)
        self.assertEqual(pending_decision(ledger, REG), decide(ledger, REG, address=True))
        tool, args, raw = events()[2]
        add(ledger, tool, args, raw.replace("7101", "7100"))
        self.assertEqual(ledger.state["pending"], [])

    def test_existing_topology_never_offers_again(self):
        for child, expected in (("sink", "displayed"), ("other", "unconfirmed")):
            ledger = build([tree(child)] + events())
            lead, = ledger.state["pending"]
            self.assertEqual(lead["topology"], expected)
            self.assertIn("effective_client_use", lead["missing"])
            self.assertIn("failure_on_configured_hop", lead["missing"])
            self.assertEqual(pending_decision(ledger, REG)[1], "reuse")
            self.assertFalse(ledger.state["V"])
        self.assertFalse(build([tree(), tree("other")] + events()).state["pending"])

    def test_failed_or_unsupported_read(self):
        ledger = build([tree() + ("unavailable",)] + events())
        self.assertFalse(ledger.state["pending"])
        ledger = build(events())
        self.assertEqual(pending_decision(ledger, {}), decide(ledger, {}, address=True))

    def test_component_scope_and_mixed_states(self):
        args = dict(node_name="node-y", service_name="kube-scheduler")
        raw = "Service: kube-scheduler\nNode: node-y\n   Active: inactive (dead)"
        event = ("CheckNodeServiceStatus", args, raw)
        ledger = build([event])
        self.assertEqual(ledger.state["pending"][0]["refs"], [1])
        self.assertFalse(ledger.evaluated)
        self.assertEqual(pending_decision(ledger, REG)[1], "no_admissible_check")
        add(ledger, event[0], args, raw.replace("inactive (dead)", "active (running)"))
        self.assertFalse(ledger.state["pending"])
        self.assertFalse(build([(event[0], args, raw.replace("node-y", "node-z"))]).state["pending"])

    def test_unconfirmed_warning_does_not_start_a_chain(self):
        raw = ("Name: p\nNamespace: ns\nLabels: app=relay\nStatus: Running\n"
               "Controlled By: ReplicaSet/parent\nEvents:\n  Warning  Unhealthy  2s probe timeout")
        seq = [("DescribeResource", dict(namespace="ns", resource_type="pod", name="p"), raw)]
        tool, args, manifest = events()[2]
        ledger = build(seq + [(tool, args, manifest.replace('"role"', '"app"'))])
        self.assertEqual(ledger.state["pending"][0]["kind"], "ownership_gap")
        self.assertEqual(pending_decision(ledger, REG)[1], "no_admissible_check")

    def test_policy_and_source_checks(self):
        with self.assertRaises(ValueError):
            pending_decision(PlacementLedger("ns"), REG)
        acq = NS(ledger=PendingLedger("ns"), records=[], registry=REG)
        with self.assertRaises(ValueError):
            advance(acq, [], pending=True)
        prompt = ""
        for event in events():
            add(acq.ledger, *event, prompt=prompt)
            prompt = advance(acq, acq.ledger.steps, address=True, pending=True)
        self.assertIn("GetServiceDependencies", prompt)
        trace = dict(steps=[vars(s) for s in acq.ledger.steps]+[dict(step_id=4, action_type="internal", prompt=prompt)])
        verify(trace, acq.ledger.entries, acq.records, address=True, pending=True)
        with self.assertRaises(ValueError):
            verify(trace, acq.ledger.entries, acq.records, address=True)
        trace["steps"][0]["observation"] += " altered"
        with self.assertRaises(ValueError):
            verify(trace, acq.ledger.entries, acq.records, address=True, pending=True)

    def test_snapshot_counterfactual(self):
        result = main()
        self.assertEqual((result["prefixes"], result["changed"]), (36, 3))
        self.assertEqual(len(result["cases"]), 4)
        for row in result["cases"]:
            self.assertTrue(row["pending"])
            self.assertFalse(row["bm_before"])
            self.assertFalse(row["original"])
        self.assertEqual(sum(r["bm_after"] for r in result["cases"]), 2)
        for row in result["cases"]:
            if row["bm_after"]:
                self.assertEqual(row["bm_drop_one"], [False, False])
        self.assertEqual(sum(len(r["proposed"]) for r in result["cases"]), 5)
        self.assertEqual(sum(r["topology"] == ["displayed"] for r in result["cases"]), 1)


class AppInput(BaseModel):
    app_name: str


REGISTRY = dict(REG, GetAppYAML=NS(args_schema=AppInput))
POD = dict(namespace="n", resource_type="pod", name="delta")
BASE = "Name: delta\nNamespace: n\nLabels: app=alpha\nControlled By: ReplicaSet/parent\n"
PROBE = BASE + """Status: Running
IP: 10.1.2.3
Containers:
  client:
    Port: 4181/TCP
    State: Running
    Ready: False
    Liveness: grpc <pod>:4181 delay=2s
    Readiness: http-get http://:4181/check delay=2s
Conditions:
  Ready False
Events:
  Warning Unhealthy 1s kubelet Readiness probe failed: Get "http://10.1.2.3:4181/check": malformed HTTP response
"""
PULL = BASE + """Status: Pending
Containers:
  client:
    Image: registry/server:old
    State: Waiting
      Reason: ErrImagePull
    Ready: False
Events:
  Warning Failed 1s kubelet Failed to pull image "registry/server:old": failed to resolve reference registry/server:old: not found
"""


def template(port=4181, image="registry/server:old"):
    labels = {"app": "alpha"}
    container = dict(image=image, readinessProbe=dict(httpGet=dict(port=port)),
                     livenessProbe=dict(grpc=dict(port=4181)))
    spec = dict(selector=dict(matchLabels=labels),
                template=dict(metadata=dict(labels=labels), spec=dict(containers=[container])))
    return json.dumps(dict(kind="Deployment", metadata=dict(name="alpha", namespace="n"), spec=spec))


def simulate(seq, early=True, registry=REGISTRY):
    ledger = PendingLedger("n")
    acq = NS(ledger=ledger, registry=registry, records=[])
    prompt = ""
    for row in seq:
        add(ledger, *row, prompt=prompt)
        prompt = advance(acq, ledger.steps, address=True, pending=True, early=early)
    trace = dict(steps=[vars(s) for s in ledger.steps]+[dict(action_type="internal", step_id=len(seq)+1,
                                                             prompt=prompt)])
    verify(trace, ledger.entries, acq.records, address=True, pending=True, early=early)
    return [r["packet"] for r in acq.records], ledger


def config(**kwargs):
    return ("GetAppYAML", {"app_name": "alpha"}, template(**kwargs))


class EarlyBindingTests(unittest.TestCase):
    def test_early_scope_without_verdict(self):
        seq = [("DescribeResource", POD, PROBE)]
        self.assertEqual(simulate(seq, early=False)[0], [None])
        packets, ledger = simulate(seq)
        self.assertEqual(packets[0]["check"]["arguments"]["name"], "parent")
        self.assertEqual(packets[0]["refs"], [1])
        self.assertTrue(ledger.evaluated)
        self.assertTrue(all(c.conditions["B"] == "unknown" for c, _ in ledger.evaluated))
        with self.assertRaises(ValueError):
            advance(NS(), [], early=True, address=True)

    def test_no_ambiguous_or_unrelated_owner(self):
        for raw in [PROBE+"Controlled By: ReplicaSet/other\n",
                    PROBE.replace("app=alpha", "app=beta,app=alpha"),
                    PROBE.replace("ReplicaSet/parent", "ReplicaSet/parent/other"),
                    PROBE.replace("malformed HTTP response", "timeout")]:
            self.assertIsNone(simulate([("DescribeResource", POD, raw)])[0][0])

    def test_only_matching_new_evidence_can_refresh(self):
        row = ("DescribeResource", POD, PROBE)
        packets, _ = simulate([row, ("GetAlerts", {}, "quiet"), config(), config()])
        self.assertEqual([p and p["goals"][0] for p in packets],
                         ["probe_pod_binding", None, "probe_template_binding", None])
        self.assertEqual(packets[2]["refs"], [1, 3])
        for port in (4182, "4181", True):
            self.assertIsNone(simulate([row, config(port=port)])[0][-1])

    def test_already_read_is_never_offered_again(self):
        rs = ("DescribeResource", dict(namespace="n", resource_type="rs", name="parent"),
              "Name: parent\nNamespace: n\nControlled By: Deployment/alpha")
        packets, _ = simulate([("DescribeResource", POD, PROBE), rs, config()])
        self.assertEqual([p["check"]["arguments"]["name"] for p in packets if p], ["parent", "alpha"])
        self.assertEqual(packets[1]["refs"], [1, 2])
        wrong = (*rs[:2], rs[2].replace("/alpha", "/other"))
        self.assertIsNone(simulate([("DescribeResource", POD, PROBE), wrong])[0][-1])

    def test_image_requires_a_matching_template(self):
        row = ("DescribeResource", POD, PULL)
        packets, _ = simulate([row, config()])
        self.assertEqual([p["check"]["tool"] for p in packets], ["GetAppYAML", "DescribeResource"])
        self.assertIsNone(simulate([row, config(image="registry/server:new")])[0][-1])
        reg = dict(REGISTRY)
        del reg["GetAppYAML"]
        self.assertIsNone(simulate([row], registry=reg)[0][0])
        self.assertIsNone(simulate([row, config() + ("failed",)])[0][-1])
