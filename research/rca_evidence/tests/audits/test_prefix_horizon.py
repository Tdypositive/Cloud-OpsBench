import unittest
from prefix_horizon import window, flags, delta, role, tags
from test_object_trajectory import grade, item


def sample(at=1,menu=(),size=5):
    return dict(history=list(range(size)),inventory=dict(at=at,menus=[dict(menu=menu)],walk=["a","b","c"]))


class Horizon(unittest.TestCase):
    def test_charge_preserved_action(self):
        self.assertEqual(window(sample(),sample(2),"delay",3),(2,["a","b"]))
        self.assertEqual(window(sample(),sample(2),"delay",1),(2,[]))
        self.assertEqual(window(sample(),sample(2),"early",3),(1,["a","b","c"]))

    def test_no_cross_world_suffix(self):
        v = sample()
        v["inventory"]["walk"] = ["a"]
        self.assertEqual(window(v,sample(2),"early",4),(1,["a"]))

    def test_short(self):
        self.assertEqual(window(sample(size=2),sample(2),"delay",4),(2,[]))
        self.assertEqual(window(sample(size=2),sample(2),"early",4),(1,["a"]))

    def test_decline_busy(self):
        self.assertEqual(window(sample(),sample(2,["x"]),"defer_busy",4),(5,[]))
        self.assertEqual(window(sample(),sample(2,["x"]),"delay",4),(2,["a","b","c"]))

    def test_no_anchor_no_offer(self):
        self.assertEqual(window(dict(history=[1,2]),{},"native",4),(2,[]))
        self.assertEqual(window(sample(),{},"delay",4),(5,[]))

    def test_competitor(self):
        d = flags([item("node/x","m",True),item("app/x","z")],grade)
        self.assertTrue(d["rival"] and d["obj"])
        self.assertFalse(d["joint"] or d["bml"])

    def test_count_both_directions(self):
        a = dict(flags([],grade),reads=3,extra=1,complete=False,manual=False,mc=.5,ordered=.2)
        b = dict(a,mc=.2,ordered=.3)
        self.assertEqual((delta(a,b)["more_mc"],delta(a,b)["less_ordered"]),(1,1))

    def test_anonymous(self):
        self.assertEqual(role({"service_name":"b"},"b","a"),"expected")
        self.assertEqual(tags("customer-a: Connection refused"),["connection","refused"])
