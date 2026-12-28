"""Synthetic counterexamples for pre-read binding and exhaustive source minima."""
from copy import deepcopy
import unittest

from blind_event_binding import compare_anchors
from blind_event_coverage import event_body
from blind_event_evidence import orders
from blind_event_preview import views
from evidence_binding import Request, Source, evaluate, exhaustive, node_request
from test_blind_event_attribution import NO, YES
from test_blind_event_coverage import raw


def before(n=1):
    return dict(question="why", candidates=[], observations=[
        dict(step=i, status="observed", tool="Read", arguments=dict(name="a"),
             spans=[dict(id=f"E{i}.0", text="seen")]) for i in range(n)])


def example(node="n.1", reverse=False):
    args = dict(resource_type="nodes", name=node)
    text = raw([YES, NO.replace("4m", "60m") if reverse else NO],
               "false" if reverse else "true").replace("n.1", node)
    state = "toward_enabled" if reverse else "toward_disabled"
    base = before()
    full, _ = event_body(base, node, text, state)
    source = Source.capture(base, ["workload"], "DescribeResource", args, -1, text)
    claim = orders(full["observations"][-1])[-1]
    return source, full, claim


class BindingTests(unittest.TestCase):
    def test_resource_scope_and_argument_order(self):
        def bind(ns):
            return Request.bind(before(), ("cluster", ns), "ready", "Read", {"name": "a", "kind": "pod"})
        goal = bind("ns")
        same = Request.bind(before(), ("cluster", "ns"), "ready", "Read", {"kind": "pod", "name": "a"})
        self.assertEqual(goal.resolve(same, "supports"), ("matched", "supports"))
        self.assertEqual(goal.resolve(bind("different"), "supports"), ("unbound", "unknown"))
        self.assertEqual(goal.resolve(same, "single"), ("matched", "unknown"))
        with self.assertRaises(ValueError):
            Request.bind(before(), [], "ready", "Read", {"name": "a"})

    def test_order_both_ways(self):
        for reverse in (True, False):
            src, body, claim = example(reverse=reverse)
            result = evaluate(src.request, src, body, claim)
            self.assertEqual(result["answer"], "challenges" if reverse else "supports")
            self.assertEqual(result["trigger"], "unknown")
            self.assertEqual(result["symptom_link"], "unknown")

    def test_unrelated_real_event_and_forged_claim(self):
        goal = example()[0].request
        src, body, claim = example("nX1", True)
        result = evaluate(goal, src, body, claim)
        self.assertEqual((result["local"], result["relation"], result["answer"]),
                         ("challenges", "other_request", "unknown"))
        self.assertEqual(evaluate(goal, src, body, dict(claim, node="n.1"))["local"], "unsupported")

    def test_input_drift(self):
        src, full, claim = example()
        for field in ("text", "question", "arg", "prior", "step"):
            body = deepcopy(full)
            event = body["observations"][-1]
            if field == "text":
                event["spans"][-1]["text"] = NO.replace("4m", "5m")
            elif field == "question":
                body["question"] = "other"
            elif field == "arg":
                event["arguments"]["name"] = "nX1"
            elif field == "prior":
                body["observations"][0]["spans"][0]["text"] = "different"
            else:
                event["step"] -= 1
            self.assertEqual(evaluate(src.request, src, body, claim)["local"], "unbound")

    def test_hidden_and_missing(self):
        src, body, claim = example()
        reduced, _ = views(body, "toward_disabled")
        one, = orders(reduced["observations"][-1])
        for value, expected in [(claim, "unsupported"), (None, "unknown"), (one, "single")]:
            result = evaluate(src.request, src, reduced, value)
            self.assertEqual(result["local"], expected)
            self.assertEqual(result["answer"], "unknown")

    def test_conflicting_state(self):
        with self.assertRaises(ValueError):
            Source.capture(before(), ["w"], "DescribeResource", dict(resource_type="nodes", name="n.1"),
                           -1, raw([YES, NO], "false"))

    def test_alias_and_wrong_type(self):
        src, body, claim = example()
        def bind(kind):
            return node_request(before(), ["workload"], "DescribeResource", dict(resource_type=kind, name="n.1"))
        self.assertEqual(bind("node"), src.request)
        with self.assertRaises(ValueError):
            bind("pod")

    def test_distinct_minima(self):
        def build(b):
            ids = {r["step"] for r in b["observations"]}
            return ({("a", "b")} if {0, 1} <= ids else set(), "q" if 2 in ids else "other")
        result = exhaustive(before(4), build)
        self.assertEqual(result["subsets"], 16)
        self.assertEqual(result["joint"]["minimum"], 2)
        self.assertEqual(result["joint_and_target"]["minimum"], 3)

    def test_subset_only(self):
        def build(b):
            return ({("c", "d")} if len(b["observations"]) == 1 else set(), None)
        result = exhaustive(before(3), build)
        self.assertEqual(result["subset_only"], 3)
        self.assertIsNone(result["joint"]["minimum"])

    def test_nonmonotone_and_duplicate(self):
        def build(b):
            return ({("a", "b")} if len(b["observations"]) in (1, 3) else set(), "q")
        result = exhaustive(before(3), build)
        self.assertEqual(result["joint"]["minima"], 3)
        self.assertEqual(result["joint"]["valid"], 4)
        invalid = before(2)
        invalid["observations"][1]["step"] = 0
        with self.assertRaises(ValueError):
            exhaustive(invalid, build)

    def test_count_shared_cases(self):
        rows = [("c", dict(masked=["m"], opposite=["a", "b"], natural=["n"])),
                ("c", dict(masked=["m2"], opposite=["d"])), ("d", dict(natural=["n2"]))]
        metrics = compare_anchors(rows)
        self.assertEqual(metrics["opposite"], dict(pairs=3, cases=1, prefixes=2))
        self.assertEqual(metrics["all_three"], dict(cases=1, prefixes=1))


if __name__ == "__main__":
    unittest.main()
