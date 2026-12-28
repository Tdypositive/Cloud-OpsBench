import json
from types import SimpleNamespace as NS
from unittest import TestCase

from reuse103 import project


def sample(name="dest", ns="team", *, empty=True):
    labels = {"role": "receiver"}
    manifest = [
        dict(kind="Deployment", metadata=dict(namespace=ns, name=name),
             spec=dict(selector=dict(matchLabels=labels),
                       template=dict(metadata=dict(labels=labels), spec=dict(containers=[dict(env=[])])))),
        dict(kind="Service", metadata=dict(namespace=ns, name=name), spec=dict(selector=labels)),
    ]
    ledger = NS(namespace=ns, entries=[], steps=[], state={})
    ledger.raw = lambda i: ledger.steps[i-1].observation

    def add(tool, args, raw):
        i = len(ledger.entries)+1
        ledger.entries.append(dict(step=i, tool=tool, args=args, status="observed", error=None))
        ledger.steps.append(NS(step_id=i, observation=raw))

    add("GetAppYAML", dict(app_name=name), "\n---\n".join(map(json.dumps, manifest)))
    add("GetResources", dict(namespace=ns, resource_type="services"),
        f"NAME TYPE CLUSTER-IP EXTERNAL-IP PORT(S) AGE\n{name} ClusterIP 10.0.0.2 <none> 7000/TCP 12m")
    log = {"error": "dial tcp 10.0.0.2:7000: connect: connection refused"}
    add("GetErrorLogs", dict(namespace=ns, service_name="source"),
        json.dumps({"patterns": [{"sample": json.dumps(log)}]}))
    add("DescribeResource", dict(namespace=ns, resource_type="deployment", name=name),
        f"Name: {name}\nNamespace: {ns}\nSelector: role=receiver")
    if empty:
        add("GetResources", dict(namespace=ns, resource_type="ep", name=name),
            f"NAME ENDPOINTS AGE\n{name} <none> 1m")
    check = dict(basis=4, tool="GetResources", arguments=dict(namespace=ns, resource_type="endpoints"))
    advice = dict(request=len(ledger.steps)+1, reason="offer",
                  packet=dict(goals=["service_impact"], refs=[4], check=check))
    return ledger, advice


class Reuse(TestCase):
    def test_rename(self):
        for name, ns in [("dest", "team"), ("unit-3", "other")]:
            self.assertEqual(project(*sample(name, ns)), dict(status="empty_row", refs=[1,4,5]))

    def test_error_is_partial(self):
        self.assertEqual(project(*sample(empty=False)), dict(status="symptom_only", refs=[1,2,3,4]))

    def test_filtered_or_unusable(self):
        for params in [dict(name="other"), dict(label_selector="x=y"), dict(namespace="other")]:
            l, a = sample()
            l.entries[-1]["args"].update(params)
            self.assertNotEqual(project(l, a)["status"], "empty_row")
        for change in [dict(status="unknown"), dict(error="timeout"), dict(step=6)]:
            l, a = sample()
            l.entries[-1].update(change)
            self.assertEqual(project(l, a)["status"], "open")

    def test_not_empty(self):
        for body in ["", "NAME ENDPOINTS AGE\ndest 10.0.0.3:80 1m",
                     "NAME ENDPOINTS AGE\nother <none> 1m", "NAME ENDPOINTS AGE\ndest <none> 1m\ndest <none> 1m"]:
            l, a = sample()
            l.steps[-1].observation = body
            self.assertEqual(project(l, a)["status"], "open")

    def test_unbound(self):
        for i in (0,3):
            l, a = sample()
            l.steps[i].observation = l.steps[i].observation.replace("receiver", "different")
            self.assertEqual(project(l, a)["status"], "open")

    def test_wrong_peer_or_port(self):
        for old, new in [("7000", "7001"), ("10.0.0.2", "10.0.0.20"), ("error", "metadata")]:
            l, a = sample(empty=False)
            l.steps[2].observation = l.raw(3).replace(old, new)
            self.assertEqual(project(l, a)["status"], "open")

    def test_ambiguous_address(self):
        l, a = sample(empty=False)
        l.steps[1].observation += "\nother ClusterIP 10.0.0.2 <none> 7000/TCP 1m"
        self.assertEqual(project(l, a)["status"], "open")

    def test_connectivity_is_not_a_receipt_for_backend(self):
        l, a = sample(empty=False)
        l.entries[2]["tool"] = "CheckServiceConnectivity"
        l.steps[2].observation = "Connection Failed"
        self.assertEqual(project(l, a)["status"], "open")

    def test_conflict(self):
        l, a = sample()
        l.state["conflicts"] = ["unresolved"]
        self.assertEqual(project(l, a)["status"], "open")

    def test_other_questions(self):
        l, a = sample()
        a["reason"] = "carry"
        self.assertIsNone(project(l, a))
        a["reason"] = "offer"
        a["packet"]["goals"].append("coverage")
        self.assertIsNone(project(l, a))
