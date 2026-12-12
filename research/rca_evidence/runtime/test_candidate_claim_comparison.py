import unittest
from candidate_claim_comparison import claim_comparisons,comparison_delta


def candidate(obj,mech,spans):
    return dict(object=obj,mechanism=mech,canonical_status="mapped",
                canonical_identity=mech+"@"+obj,edges=[dict(condition="M",direction="supports",
                    independent_candidate_check="unknown",citations=[
                        dict(observation_sha256=h,start=s,end=e,ref=r) for h,s,e,r in spans])])


class ClaimComparisonTests(unittest.TestCase):
    def setUp(self):
        self.a=candidate("app/sample","cause_a",[("same",2,7,1),("only_a",0,3,2)])
        self.b=candidate("app/sample","cause_b",[("same",4,9,3)])
        self.semantic={"H_proposed":{"a":self.a,"b":self.b}}
        self.values={}

    def test_shared_span_and_different_sources(self):
        row,=claim_comparisons(self.semantic,self.values)
        self.assertEqual(row["axis"],"mechanism")
        self.assertEqual(row["shared_source_refs"],[1,3])
        self.assertEqual(row["overlapping_literal_refs"],[1,3])
        self.assertEqual(row["separately_cited_source_refs"],[[2],[]])
        self.assertIn("not_verified",row["scope"])

    def test_distinct_spans_not_same_fact(self):
        self.b["edges"][0]["citations"][0]["start"]=7
        row,=claim_comparisons(self.semantic,self.values)
        self.assertEqual(row["shared_source_refs"],[1,3])
        self.assertEqual(row["overlapping_literal_refs"],[])

    def test_not_all_candidates_are_competitors(self):
        self.b["object"]="app/other"
        self.assertEqual(claim_comparisons(self.semantic,self.values),[])
        self.b["mechanism"]="cause_a"
        self.b["canonical_identity"]="cause_a@app/other"
        row,=claim_comparisons(self.semantic,self.values)
        self.assertEqual(row["axis"],"location")

    def test_exclude_inactive_or_refuted_claims(self):
        self.values[self.b["canonical_identity"]]={"M":"refuted"}
        self.assertEqual(claim_comparisons(self.semantic,self.values),[])
        self.values={}
        self.b["edges"][0]["independent_candidate_check"]="disagrees"
        self.assertEqual(claim_comparisons(self.semantic,self.values),[])

    def test_delta_does_not_lose_undelivered_changes(self):
        rows=[{"candidates":[str(i),"x"]} for i in range(5)]
        delta,cursor=comparison_delta(rows,{})
        self.assertEqual(len(delta["changed"]),3)
        self.assertEqual(delta["pending"],2)
        delta,cursor=comparison_delta(rows,cursor)
        self.assertEqual(len(delta["changed"]),2)
        self.assertEqual(delta["pending"],0)
        delta,cursor=comparison_delta([],cursor)
        self.assertEqual(len(delta["withdrawn"]),3)
        delta,cursor=comparison_delta([],cursor)
        self.assertEqual(len(delta["withdrawn"]),2)
        self.assertEqual(cursor,{})
