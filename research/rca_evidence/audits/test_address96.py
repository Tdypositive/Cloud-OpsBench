"""Counterexamples and receipt boundaries. No model calls or answer labels."""
import json
from itertools import permutations
from types import SimpleNamespace as NS
import unittest
from unittest.mock import patch

import cdea_integrated as g
from cdea_address_comparison import compare
import native_main_experiment as main
from test_evidence88 import REG, empty, append


def inputs(host="mid", target="store", port=2000, ns="n"):
    label = {"role": host}
    meta = {"namespace": ns, "name": host}
    env = [{"name": "DST", "value": f"{target}:{port+1}"}]
    dep = dict(kind="Deployment", metadata=meta, spec=dict(selector=dict(matchLabels=label),
               template=dict(metadata=dict(labels=label), spec=dict(containers=[dict(env=env)]))))
    svc = dict(kind="Service", metadata=meta, spec=dict(selector=label))
    table = ("NAME TYPE CLUSTER-IP EXTERNAL-IP PORT(S) AGE\n"
             f"{host} ClusterIP 10.0.0.1 <none> 80/TCP 1m\n"
             f"{target} ClusterIP 10.0.0.2 <none> {port}/TCP 1m")
    return [("GetErrorLogs", f"lookup {host} on resolver: no such host", dict(namespace=ns, service_name="web")),
            ("GetResources", table, dict(namespace=ns, resource_type="services")),
            ("GetAppYAML", json.dumps(dep)+"\n---\n"+json.dumps(svc), dict(app_name=host))]


def build(events):
    l = empty()
    l.actions = []
    for tool, raw, args in events:
        append(l, tool, raw, **args)
    return l


def with_pod(port):
    l = build(inputs())
    append(l, "DescribeResource", "Name: mid\nNamespace: n\nSelector: role=mid\nEndpoints: 10.1.2.3:80",
           resource_type="service", namespace="n", name="mid")
    append(l, "DescribeResource", "Name: back\nNamespace: n\nLabels: role=mid\nStatus: Running\n"
           "IP: 10.1.2.3\nContainers:\n  server:\n    Environment:\n      DST: store:"+str(port)+
           "\nConditions:\n  Ready True\n", resource_type="pod", namespace="n", name="back")
    return l


class TestAddress(unittest.TestCase):
    def test_permutation_and_rename(self):
        for host, target, port in (("mid", "store", 2000), ("node-x", "ship", 9000)):
            for seq in permutations(inputs(host, target, port)):
                l = build(seq)
                rows, reason = g.decide(l, REG, address=True)
                self.assertEqual(reason, "reuse")
                row, = rows
                self.assertEqual(row["refs"], [1, 2, 3])
                self.assertEqual(row["template_edge"], [host, target])
                self.assertEqual(row["lookup_failed"], ["web", host])
                self.assertEqual(row["service_tcp_port"], port)
                self.assertNotIn("endpoint_pod_env_port", row)
                self.assertTrue({"rank", "check", "root_cause", "fault_object"}.isdisjoint(row))
                self.assertFalse(any("template_edge" in p for p in g.decide(l, REG)[0]))

    def test_binding_and_no_delta_controls(self):
        for i, old, new in [
            (0, "lookup mid", "lookup unrelated"), (0, "no such host", "timeout"),
            (1, "2000/TCP", "2001/TCP"), (1, "2000/TCP", "2000/TCP,2001/TCP"),
            (1, "2000/TCP", "2000/UDP"), (1, "2000/TCP", "70000/TCP"),
            (1, "store ClusterIP", "store ExternalName"),
            (2, '"namespace": "n"', '"namespace": "x"'), (2, "store:2001", "outside:2001"),
            (2, "store:2001", "store:65536"), (2, "store:2001", "store:$(PORT)"),
            (2, "store:2001", "store.ns:2001"), (2, "store:2001", "http://store:2001"),
            (2, '"name": "DST"', '"name": "D", "name": "DST"'),
            (2, '"role": "mid"', '"role": "other"'),
            (2, '"env":', '"envFrom": [{}], "env":'),
            (2, '"containers": [', '"containers": [{}, '),
        ]:
            with self.subTest(old=old, new=new):
                seq = inputs()
                tool, raw, args = seq[i]
                self.assertIn(old, raw)
                seq[i] = (tool, raw.replace(old, new, 1), args)
                self.assertIsNone(compare(build(seq)))

    def test_scope_conflict(self):
        seq = inputs()
        for extra in [("DescribeResource", "Name: store\nNamespace: n\nPort: grpc 2001/TCP",
                       {"namespace":"n", "resource_type":"service", "name":"store"}),
                      inputs("rival")[0], inputs(port=600)[1], inputs(port=600)[2],
                      ("GetServiceDependencies", "[Downstream (Calls)]:\nmid\n└── other",
                       {"service_name":"mid"})]:
            self.assertIsNone(compare(build([extra]+seq)))
        l = build(seq)
        l.state["conflicts"] = [1]
        self.assertEqual(g.decide(l, REG, address=True), ([], "conflict"))

    def test_override_and_agreement(self):
        for port in (2000, 2001):
            row = compare(with_pod(port))
            self.assertEqual(row["endpoint_pod_env_port"], port)
            self.assertEqual(row["refs"], [1, 2, 3, 4, 5])
            self.assertEqual("Pod and template differ" in row["limit"], port == 2000)

    def test_receipt_integrity_and_no_repeat(self):
        l = build(inputs())
        a = NS(ledger=l, registry=REG, records=[])
        self.assertTrue(g.advance(a, l.steps, address=True))
        self.assertFalse(g.advance(a, l.steps, address=True))
        a.records.clear()
        l.steps[1].observation += "tampered"
        self.assertFalse(g.advance(a, l.steps, address=True))

    def test_version_is_frozen_and_standalone(self):
        opts = dict(cohort_digest="a", model="offline", temperature=0, qwen=False, seed=2,
                    settings=dict(tools=8, models=8, diagnostic_tokens=300, review_tokens=300),
                    selected_arms=["native_baseline", "native_cdea"], address_guidance=True,
                    evidence_guidance=True)
        for change in (dict(address_guidance=1), dict(evidence_guidance=False),
                       dict(selected_arms=["native_cdea", "native_asrs"])):
            with self.assertRaises(ValueError):
                main.make_plan(None, ["x"], **(opts | change))
        with (patch.object(main, "revision", return_value="dev"),
              patch.object(main, "case_fingerprint", return_value={}),
              patch.object(main, "research_source_fingerprint", return_value={}),
              patch.object(main, "native_source_fingerprint", return_value={})):
            p = main.make_plan(None, ["x"], **opts)
            main.verify_plan(None, p)
            self.assertEqual(main.frozen_cdea_policy(p, True), g.ADDRESS_POLICY)
            self.assertIsNone(main.frozen_cdea_policy(p, False))
            with self.assertRaises(ValueError):
                main.verify_plan(None, {k:v for k,v in p.items() if k != "address_guidance"})
