"""No caller needs a model or a benchmark fixture for these contracts."""
from pathlib import Path
from types import SimpleNamespace as NS
import importlib.util
import json
import sys
import unittest

from pydantic import BaseModel
from cdea_actions import validated_arguments
from proposals115 import direction, generate, identity, relations, verdict


class Schema(BaseModel):
    name: str
    resource_type: str
    namespace: str | None = None


def key(tool, args, registry, ns):
    a = validated_arguments(tool, args, registry, ns)
    return None if a is None else (tool, json.dumps(a, sort_keys=True))


def proposals(raw, args=None, prior=False, registered=True):
    records = [("GetResources", args or dict(resource_type="pods", namespace="demo"), raw)]
    if prior:
        records.append(("DescribeResource", dict(resource_type="pod", name="p", namespace="demo"), "old"))
    entries = [dict(step=i, tool=t, args=a, status="observed") for i,(t,a,_) in enumerate(records,1)]
    steps = [NS(step_id=i, action_input=a, observation=r, error=None)
             for i,(_,a,r) in enumerate(records,1)]
    reg = {"DescribeResource": NS(args_schema=Schema)} if registered else {}
    return generate(NS(entries=entries, steps=steps, namespace="demo"), reg, key, {1}, [])[0]


LIST = "NAME READY STATUS RESTARTS AGE\np 0/1 Pending 0 1m\n"
POD = "Name: p\nNamespace: demo\nControlled By: ReplicaSet/r\nNode: n/10.0.0.1\n"
COND = "Conditions:\n  Type Status\n  Ready False\n"
ACTION = "Action: GetResources\nAction Input: {\"resource_type\":\"pods\",\"namespace\":\"demo\"}"


class Contract(unittest.TestCase):
    def test_inventory_and_alias(self):
        self.assertEqual(len(proposals(LIST)), 1)
        self.assertFalse(proposals(LIST, prior=True))
        self.assertFalse(proposals(LIST, registered=False))
        self.assertFalse(proposals(LIST.replace("0/1", "1/1")))
        self.assertFalse(proposals(LIST.replace("Pending", "Completed")))

    def test_scope(self):
        for args in [dict(resource_type="pods", namespace="other"),
                     dict(resource_type="pods", namespace="demo", name="q")]:
            self.assertFalse(proposals(LIST, args))
        self.assertFalse(proposals(LIST + "p 0/1 Pending 0 1m\n"))
        self.assertFalse(identity(POD + "Name: p\n", "pods", "p", "demo"))

    def test_explicit_relations(self):
        def kinds(raw):
            args = dict(name="p", namespace="demo", resource_type="pod")
            return {r[2] for r in relations("DescribeResource", args, raw, "demo")}
        self.assertEqual(kinds(POD + COND), {"replicasets", "nodes"})
        self.assertEqual(kinds(POD), {"replicasets"})
        self.assertFalse(kinds(POD.replace("demo", "other")))
        self.assertFalse(kinds(POD.replace("ReplicaSet/r", "something-like-r")))
        self.assertFalse(kinds(POD + "Controlled By: ReplicaSet/q\n"))

    def test_unknown_is_not_refutation(self):
        for x in ["", "Ready False", COND.replace("False", "Unknown"), COND + COND]:
            self.assertEqual(verdict(x, "node_ready"), "unknown")
        self.assertEqual(verdict(COND, "pod_ready"), "support")
        self.assertEqual(verdict(COND.replace("False", "True"), "pod_ready"), "challenge")
        self.assertEqual(verdict("Controlled By: <none>", "owner"), "challenge")
        self.assertEqual(verdict("Replicas: 3 desired | 1 updated | 3 total", "replicas"), "unknown")
        self.assertEqual(verdict("Replicas: 3 desired | 1 current", "replicas"), "support")

    def test_original_parser(self):
        path = Path(__file__).resolve().parents[4]/"agents/cloudops_skill_agent/runtime/core.py"
        spec = importlib.util.spec_from_file_location("_native_parser115", path)
        mod = importlib.util.module_from_spec(spec)
        sys.modules[spec.name] = mod
        try:
            spec.loader.exec_module(mod)
        finally:
            sys.modules.pop(spec.name)
        parser = mod.OutputParser()
        prefix = "Thought: Inspect status.\nCDEA_DIRECTION=pod_ready\n"
        msg = prefix + ACTION
        pool = proposals(LIST)
        self.assertEqual(direction(msg, parser, pool), pool[0].action)
        for k in ("type", "action_name", "action_input"):
            self.assertEqual(parser.parse(ACTION)[k], parser.parse(msg)[k])
        for bad in [ACTION, msg + "\nextra", msg + "\n" + ACTION, prefix + msg,
                    prefix + "Action: DescribeResource\n" + ACTION,
                    msg.replace("pod_ready", "invented"), msg.replace("GetResources", "Submit")]:
            self.assertIsNone(direction(bad, parser, pool))
        self.assertIsNone(direction(msg, parser, []))
        self.assertIsNone(direction(msg, parser, proposals(LIST + "q 0/1 Pending 0 1m\n")))


if __name__ == "__main__":
    unittest.main()
