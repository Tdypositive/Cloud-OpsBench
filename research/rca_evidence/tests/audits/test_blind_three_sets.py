import unittest
from blind_three_sets import subsets, summarize, observed
from blind_three_arm import schedule
from blind_node_review import dump
from test_blind_three_arm import row


class Sets(unittest.TestCase):
    def test_same_object_does_not_decide_mechanism(self):
        r = row()
        sets = subsets(r, str.lower)
        self.assertEqual(sets["both"], {"a", "b"})
        result = summarize([r], [sets], [{"b"}])
        self.assertEqual(result["lead_wrong"]["both_unique_right"], 0)
        self.assertEqual(result["lead_wrong"]["both_covered"], 1)

    def test_different_object_can_exclude_truth(self):
        r = row()
        r["body"]["candidates"][1]["fault_object"] = "N.1"
        sets = subsets(r, str.lower)
        self.assertEqual(sets["focus"], {"b"})
        self.assertEqual(sets["both"], {"a"})
        result = summarize([r], [sets], [{"b"}])
        self.assertEqual(result["all"]["both_covered"], 0)

    def test_ambiguous_object_string_is_not_a_match(self):
        r = row()
        r["body"]["candidates"][1]["fault_object"] = "n.11"
        self.assertFalse(subsets(r, str.lower)["focus"])

    def test_exact_focus_and_alternative(self):
        r = row()
        r["body"]["candidates"].append(dict(id="c", root_cause="b", fault_object="n.1"))
        slots = schedule([r])
        replies = [dict(prompt_sha256=slots[0][2], text=dump(dict(choice="c", evidence_ids=[])))]
        result = observed(slots, replies, {r["prefix"]: subsets(r, str.lower)}, str.lower)
        self.assertEqual(result["A"]["changed_to_focus"], 1)
        self.assertEqual(result["A"]["same_mechanism_in_intersection"], 1)
