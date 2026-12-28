"""Synthetic node names, overlapping ages and incomplete joint covers."""
import unittest

from cdea_node_history import node_history, exclusive_cordon, age_bounds


class Events(unittest.TestCase):
    def setUp(self):
        self.prefix = "Name: n-a\nUnschedulable: true\nEvents:\n"
        self.ready = " Normal NodeSchedulable 2m18s (x3 over 7m45s) kubelet Node n-a status is now: NodeSchedulable\n"
        self.block = " Normal NodeNotSchedulable 86s (x4 over 9m37s) kubelet Node n-a status is now: NodeNotSchedulable\n"

    def status(self, rows):
        return node_history(self.prefix+rows, "n-a")["status"]

    def test_order(self):
        for rows in (self.ready+self.block, self.block+self.ready):
            self.assertEqual(self.status(rows), "toward_disabled")

    def test_rename(self):
        raw = (self.prefix+self.ready+self.block).replace("n-a", "db.x-20")
        self.assertEqual(node_history(raw, "db.x-20")["status"], "toward_disabled")

    def test_other_node(self):
        self.assertEqual(self.status(self.ready+self.block.replace("n-a","n-b")), "ambiguous_event")

    def test_wrong_name(self):
        self.assertEqual(node_history(self.prefix+self.ready+self.block, "n-b")["status"], "identity_unverified")

    def test_duplicate(self):
        self.assertEqual(self.status(self.ready*2+self.block), "ambiguous_event")

    def test_malformed_age(self):
        self.assertEqual(self.status(self.ready.replace("2m18s","18s2m")+self.block), "invalid_age")
        self.assertIsNone(age_bounds("10m1m"))

    def test_overlap(self):
        self.assertEqual(self.status(self.ready.replace("2m18s","2m")+self.block), "order_unknown")

    def test_touching_intervals(self):
        self.assertEqual(self.status(self.ready.replace("2m18s","88s")+self.block), "order_unknown")

    def test_state_conflict(self):
        self.assertEqual(self.status(self.ready+self.block.replace("86s","180s")), "state_conflict")

    def test_recovery_direction(self):
        self.prefix=self.prefix.replace("true","false")
        self.assertEqual(self.status(self.ready+self.block.replace("86s","180s")), "toward_enabled")

    def test_missing_opposite(self):
        for rows in ("<none>", self.ready, self.block):
            self.assertEqual(self.status(rows), "no_pair")

    def test_untrusted_source(self):
        self.assertEqual(self.status(self.ready+self.block.replace("kubelet","another")), "ambiguous_event")

    def test_wrong_message(self):
        self.assertEqual(self.status(self.ready+self.block.replace("now: NodeNot","now: Node")), "ambiguous_event")

    def test_no_cross_receipt(self):
        raw=self.prefix+self.ready+self.prefix+self.block
        self.assertNotEqual(node_history(raw, "n-a")["status"], "toward_disabled")

    def test_single_candidate_node(self):
        self.assertEqual(exclusive_cordon(set("abcd"),set("ad"),set("abc")), "d")

    def test_incomplete_domain(self):
        self.assertIsNone(exclusive_cordon(set("abcd"),set("ab"),set("bc")))

    def test_multiple_options(self):
        self.assertIsNone(exclusive_cordon(set("abcd"),set("abc"),set("cd")))

    def test_alone_sufficient(self):
        self.assertIsNone(exclusive_cordon(set("ab"),set("ab"),set("a")))
        self.assertIsNone(exclusive_cordon(set("ab"),set("b"),set("ab")))
