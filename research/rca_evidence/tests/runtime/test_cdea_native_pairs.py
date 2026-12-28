"""Pair comparator rejects confounded comparisons; no native reads."""
import unittest
from copy import deepcopy
from cdea_native_pairs import BASE,NEW,LIMIT,compare


class NativePairComparatorTest(unittest.TestCase):
    def inputs(self):
        plan={"pool":"pool","selected":"a","cdea":"a","direct":"a",
              "feasible":2,"status":"same","quality":None,"quality_changed":False,
              "joint":None,"joint_changed":False}
        prefix={"fingerprint":"same","logic":"state","advisor":plan,"snapshots":{}}
        row={"case":"boutique/demo/1","prefixes":[prefix],"reads":3,"observed":3,
             "final_local":[],"final_qualified":[],"ceiling_reached":False}
        a={"revision":BASE,"limit":LIMIT,"records":[dict(deepcopy(row),strategy=s) for s in ("direct_fill","cdea")]}
        b=deepcopy(a);b["revision"]=NEW
        return a,b

    def test_counts_and_privacy(self):
        import json
        a,b=self.inputs()
        for row in b["records"]:
            p=row["prefixes"][0]["advisor"]
            p.update(cdea="private-alternative",quality="evaluated",joint="evaluated",joint_changed=True)
        result=compare(a,b)
        self.assertEqual(result["counts"]["pairs"],2)
        self.assertEqual(result["plans"]["advisor"]["cdea_changed"],2)
        self.assertEqual(result["plans"]["advisor"]["joint_evaluated"],2)
        self.assertNotIn("private-alternative",json.dumps(result))

    def test_confounds_rejected(self):
        for field,value in (("pool","different"),("direct","different")):
            a,b=self.inputs()
            b["records"][0]["prefixes"][0]["advisor"][field]=value
            with self.assertRaises(ValueError):
                compare(a,b)
        for field in ("fingerprint","logic"):
            a,b=self.inputs()
            b["records"][0]["prefixes"][0][field]="different"
            with self.assertRaises(ValueError):
                compare(a,b)

    def test_policy_divergence_only_allowed_for_cdea(self):
        a,b=self.inputs()
        tail=deepcopy(b["records"][1]["prefixes"][0]);tail["fingerprint"]="later"
        b["records"][1]["prefixes"].append(tail)
        result=compare(a,b)
        self.assertEqual(result["counts"]["same_full_trajectory"],1)
        b["records"][0]["prefixes"].append(tail)
        with self.assertRaises(ValueError):
            compare(a,b)


if __name__=="__main__":
    unittest.main()
