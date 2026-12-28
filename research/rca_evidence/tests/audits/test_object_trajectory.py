import unittest
from object_trajectory import describe


def item(obj, cause, supported=False):
    return dict(fault_object=obj,root_cause=cause,flags=["supported" if supported else "unknown"]*4)


def grade(p):
    ca, fa = p["fault_object"]=="app/x", p["root_cause"]=="m"
    return dict(CA=ca, FA=fa, JRA=ca and fa)


def record(lead, pool, final=None):
    return dict(draft=[lead],timeline=[dict(tool="read", resource=None,status="observed",pool=pool)],
                final=final, actions=[],source="test",binding="test",model_calls=1,later_tools=0)


class Trajectory(unittest.TestCase):
    def test_wrong_object_same_mechanism(self):
        good = item("app/x","m",True)
        group,c,_ = describe(record(item("node/x","m"),[good],good),grade)
        self.assertEqual(group,"object_only_wrong")
        self.assertTrue(c["union_bm_joint"] and c["end_joint"] and c["changed_object"])

    def test_no_merging_fields(self):
        group,c,_ = describe(record(item("app/x","other"),[item("node/x","m")]),grade)
        self.assertEqual(group,"mechanism_only_wrong")
        self.assertFalse(c["union_joint"] or c["end_wrong_object"])

    def test_transient_and_regression(self):
        good = item("app/x","m")
        r = record(good,[good],item("node/x","m"))
        r["timeline"].append(dict(r["timeline"][0],pool=[]))
        _,c,_ = describe(r,grade)
        self.assertTrue(c["ever_joint"] and c["end_wrong_object"])
        self.assertFalse(c["pool_joint"] or c["union_bm_joint"])
