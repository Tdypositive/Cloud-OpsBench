"""Pairwise relevance must not turn missing context into independence."""
import unittest
from dataclasses import replace
from itertools import product
from asrs_decision import Candidate, Finding
from asrs_relations import assess_relation, Relation, Obligation
from asrs_bounded import graded_decide
import test_asrs_bounded


class RelationTest(unittest.TestCase):
    def setUp(self):
        f=test_asrs_bounded.BoundedTest()
        rows=f.rows(f.fixture(proto="UDP"),test_asrs_bounded.PROTOCOL)
        self.lead,self.info=rows[0]
        self.rows=rows
        self.p=Finding(frozenset({1}))
        self.u=Finding()
        self.n=Finding(negative=frozenset({2}))
        self.c=Finding(source_conflicts=frozenset({3}))

    def rival(self,b=None,m=None,l=None,x=None):
        return Candidate("other_cause@app/other","snapshot",self.p if b is None else b,
                         self.p if m is None else m,self.u if l is None else l,self.u if x is None else x)

    def test_cross_scope_positive_unknown_is_blocking(self):
        rival=self.rival()
        detail={"competition_scope_key":["other"],"candidate_source":"draft"}
        rel=assess_relation(self.lead,self.info,rival,detail)
        self.assertEqual(rel.relation,Relation.UNKNOWN)
        self.assertEqual(rel.obligation,Obligation.BLOCKING)
        gate=graded_decide(self.rows+[(rival,detail)],proposed=self.lead.identity,
                           format_valid=True,remaining_tools=0,remaining_models=0)
        self.assertEqual(gate["decision"],"abstain")
        row=next(r for r in gate["rival_matrix"] if r.get("candidate")==rival.identity)
        self.assertEqual(row["relation_state"],"unknown")
        self.assertEqual(row["stop_obligation"],"blocking")

    def test_same_effect_positive_and_local_refutation_not_independence(self):
        detail={"competition_scope_key":self.info["competition_scope_key"]}
        self.assertEqual(assess_relation(self.lead,self.info,self.rival(),detail).relation,Relation.COMPETING)
        refuted=assess_relation(self.lead,self.info,self.rival(m=self.n),detail)
        self.assertEqual(refuted.relation,Relation.UNKNOWN)
        self.assertEqual(refuted.obligation,Obligation.LOCAL_REFUTATION)

    def test_missing_scope_or_topology_not_independence(self):
        for detail in ({},{"competition_scope_key":["different"]},{"candidate_source":"draft","dependency_edges":[]}):
            rel=assess_relation(self.lead,self.info,self.rival(b=self.u,m=self.u),detail)
            self.assertEqual(rel.relation,Relation.UNKNOWN)
            self.assertIn(rel.obligation,{Obligation.UNRESOLVED,Obligation.NOT_ASSESSED})

    def test_conflicts_never_discharge_obligation(self):
        for k in "BMLX":
            args={k.lower():self.c}
            rel=assess_relation(self.lead,self.info,self.rival(**args),{})
            self.assertEqual(rel.obligation,Obligation.BLOCKING)

    def test_boolean_compatibility_for_unwitnessed_pairs(self):
        # Exhaust all four-valued condition vectors, with and without
        # shared scope and draft provenance. No semantic relation witness.
        for vector in product((self.p,self.u,self.n,self.c),repeat=4):
            rival=self.rival(*vector)
            local=[rival.conditions[k] for k in "BML"]
            for same,draft in product((True,False),repeat=2):
                info={"competition_scope_key":self.info["competition_scope_key"] if same else ["other"],
                      "candidate_source":"draft" if draft else "observed"}
                assessment=assess_relation(self.lead,self.info,rival,info)
                if "conflict" in rival.conditions.values():
                    expected=Obligation.BLOCKING
                elif "refuted" in local:
                    expected=Obligation.LOCAL_REFUTATION
                elif local[0]=="supported" and "supported" in local[1:]:
                    expected=Obligation.BLOCKING
                elif same or draft:
                    expected=Obligation.UNRESOLVED
                else:
                    expected=Obligation.NOT_ASSESSED
                self.assertEqual(assessment.obligation,expected)
                self.assertNotEqual(assessment.relation,Relation.INDEPENDENT)


if __name__=="__main__":
    unittest.main()
