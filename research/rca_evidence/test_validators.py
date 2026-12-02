import unittest
from validators import load, Observation, Assessment, classify, state, eligible, stop, Check, choose_check

RULES = load("evidence_rules.json")["rules"]
SCOPE = ("incident", "snapshot", "bound-object", "attempt")
OBS = Observation("o", "DescribeResource", SCOPE, "synthetic evidence", "recorded", True)
OBSERVATIONS = {"o": OBS}

def assessment(bundle, scope=SCOPE, ids=("o",), verified=True):
    return Assessment(bundle["id"], scope, frozenset(bundle["requires"]), ids, verified, True)

class FoundationTests(unittest.TestCase):
    def test_catalog(self):
        info = load("information_items.json")
        tools = load("tool_capabilities.json")
        ids = {r["id"] for r in RULES}
        self.assertEqual(len(RULES), 57)
        self.assertEqual(len(ids), 57)
        self.assertEqual(len({t["name"] for t in tools["tools"]}), 12)
        known = set(info["information_items"]) | set(info["binding_items"])
        for r in RULES:
            self.assertTrue(set(r["competitors"]) <= ids)
            for b in r["support"] + r["refute"] + r["attribution"]:
                self.assertTrue(set(b["requires"]) <= known)
        for c in tools["checks"]:
            self.assertTrue(set(c["requires"] + c["possible_outputs"]) <= known)
            self.assertIn(c["tool"], {t["name"] for t in tools["tools"]})
            self.assertTrue({v[1:] for v in c["args"].values() if isinstance(v,str) and v.startswith("$")} <= set(c["requires"]))
    def test_all_57_normalized_states(self):
        for r in RULES:
            with self.subTest(rule=r["id"]):
                s, n, l = (assessment(r[k][0]) for k in ("support","refute","attribution"))
                self.assertEqual(state(r, [], SCOPE, OBSERVATIONS), "U")
                self.assertEqual(state(r, [s], SCOPE, OBSERVATIONS), "S")
                self.assertEqual(state(r, [n], SCOPE, OBSERVATIONS), "R")
                self.assertEqual(state(r, [s,n], SCOPE, OBSERVATIONS), "C")
                self.assertFalse(eligible(r,[s],SCOPE,OBSERVATIONS,binding_verified=True,competitor_inventory_complete=True))
                self.assertFalse(eligible(r,[s,l],SCOPE,OBSERVATIONS,binding_verified=True,competitor_inventory_complete=True,relevant_competitors=("other",)))
                self.assertTrue(eligible(r,[s,l],SCOPE,OBSERVATIONS,binding_verified=True,competitor_inventory_complete=True,relevant_competitors=("other",),excluded_competitors=("other",)))
    def test_invalid_provenance(self):
        r = RULES[0]
        a = assessment(r["support"][0])
        for text in ("Connection failed","No resources found","Error from server (NotFound)"):
            o = Observation("o","GetResources",SCOPE,text)
            self.assertEqual(classify(o),"ambiguous")
            self.assertEqual(state(r,[a],SCOPE,{"o":o}),"U")
        self.assertEqual(state(r,[a],SCOPE,{}),"U")
        self.assertEqual(state(r,[assessment(r["support"][0],scope=("other",))],SCOPE,OBSERVATIONS),"U")
    def test_planning(self):
        a = Check(("a",),frozenset({"ns"}),frozenset({"pod"}))
        b = Check(("b",),frozenset({"pod"}),frozenset({"event"}))
        self.assertEqual(choose_check({"ns"},[{"event"}],[a,b]),a)
        self.assertEqual(choose_check({"ns","pod"},[{"event"}],[a,b]),b)
        self.assertIsNone(choose_check({"ns"},[{"event"}],[a,b],executed=[a.key]))
    def test_stop(self):
        self.assertEqual(stop(["h"],0,[]),"Accept")
        self.assertEqual(stop(["h","i"],2,["q"]),"Continue")
        self.assertEqual(stop([],0,["q"]),"Abstain")

if __name__ == "__main__":
    unittest.main()
