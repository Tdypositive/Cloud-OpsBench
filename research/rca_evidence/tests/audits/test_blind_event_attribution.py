"""Phase 58 synthetic tests. No model, archive or case metadata needed."""
import unittest

from blind_event_preview import views
from blind_event_attribution import change, coverage, event_roles, summarize


def event(lines, name="n.1"):
    offset = 37
    spans = []
    for line in ["Events:\n"] + lines:
        spans.append(dict(id=f"E-1.{offset}", text=line))
        offset += len(line)
    return dict(step=-1, tool="DescribeResource", status="observed", arguments=dict(name=name), spans=spans)


def row(state, age):
    return f"  Normal {state} {age} kubelet Node n.1 status is now: {state}\n"


YES = row("NodeSchedulable", "22m")
NO = row("NodeNotSchedulable", "4m")
A = dict(root_cause="m", fault_object="x")
B = dict(root_cause="k", fault_object="x")


class EventAudit(unittest.TestCase):
    def test_reversed_display_and_coverage(self):
        e = event([NO, YES])
        older, newer = roles = event_roles(e, "toward_disabled")
        self.assertEqual(older, e["spans"][2]["id"])
        for refs, label in ((roles, "both"), ([older], "earlier_only"), ([newer], "later_only"),
                            (["E-1.37"], "other_section_line"), (["E-2.37"], "outside_section")):
            self.assertEqual(coverage(roles, refs, e), label)

    def test_recover_and_ambiguous(self):
        e = event([YES, row("NodeNotSchedulable", "60m")])
        self.assertTrue(event_roles(e, "toward_enabled"))
        with self.assertRaises(ValueError):
            event_roles(e, "toward_disabled")
        for rows in ([YES, NO, NO], [YES, NO.replace("4m", "21m")], [YES, NO.replace("4m", "?")],
                     [YES + NO], [YES], [YES, NO.replace("n.1", "nX1")]):
            with self.assertRaises(ValueError):
                event_roles(event(rows), "toward_disabled")

    def test_exact_offset(self):
        e = event([YES, NO])
        e["spans"][-1]["id"] = "E-1.0"
        with self.assertRaises(ValueError):
            event_roles(e, "toward_disabled")

    def test_no_pair(self):
        self.assertIsNone(event_roles(event([]), "no_pair"))
        self.assertIsNone(event_roles(event([YES]), "no_pair"))
        with self.assertRaises(ValueError):
            event_roles(event([YES, NO]), "no_pair")

    def test_withhold_only_older_event(self):
        for rows in ([YES, NO], [NO, YES]):
            body = dict(candidates=[A, B], observations=[event(rows)])
            reduced, full = views(body, "toward_disabled")
            self.assertEqual(full, dict(candidates=[A, B], observations=[event(rows)]))
            self.assertEqual(reduced["candidates"], full["candidates"])
            self.assertEqual(reduced["observations"][0]["spans"],
                             [s for s in event(rows)["spans"] if s["text"] != YES])

    def test_controls_and_duplicate_id(self):
        body = dict(observations=[event([])])
        self.assertEqual(views(body, "no_pair"), (body, body))
        with self.assertRaises(ValueError):
            views(dict(observations=[event([]), event([YES, NO])]), "toward_disabled")

    def test_choice_changes(self):
        self.assertEqual(change(A, dict(A, id="different")), "same")
        self.assertEqual(change(A, B), "mechanism")
        self.assertEqual(change(A, dict(A, fault_object="y")), "object")
        self.assertEqual(change(A, dict(B, fault_object="y")), "both")
        self.assertEqual(change(A, None), "to_abstain")

    def test_cases_and_harm(self):
        pairs = [("a", A, B, 0, 1, "later_only", B),
                 ("a", A, B, 0, 0, "both", B),
                 ("b", B, A, 1, 0, "both", B)]
        s = summarize(pairs)
        self.assertEqual(s["case_delta"], -0.25)
        self.assertEqual(s["shifts"]["mechanism_miss"], 1)
        self.assertEqual(s["references"]["both_loss"], 1)
        self.assertEqual(s["target"]["toward_gain"], 1)
        self.assertEqual(s["target"]["away_loss"], 1)
        self.assertIsNone(summarize([])["case_delta"])


if __name__ == "__main__":
    unittest.main()
