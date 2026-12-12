"""Offline regression for review-on-demand primitives and immutable IDs."""
import unittest
from copy import deepcopy

from asrs_adaptive_review import normalize_incident_response, review_requirement, strictly_qualified
from asrs_incident_bounded_review import validate_response
from test_asrs_ranked_stop import RankedStop


class AdaptiveReviewTest(unittest.TestCase):
    def setUp(self):
        f = RankedStop()
        f.setUp()
        self.packet = f.packet
        self.response = f.response
        self.mixed = f.prepare(source=f.test.review(f.test.rows))["packet"]
        self.mixed_response = dict(packet_id=self.mixed["packet_id"],
            verdict="incident_association_supported", witness_ids=[1],
            material_alternative_present=False, rationale="Controlled comparison.",
            alternative_checks=[dict(span_id=i,witness_id=1,reason="Controlled comparison.")
                                for i in __import__("asrs_incident_bounded_review").other_indications(self.mixed)])

    def test_exact_decimal_and_hash_preserve_original_and_verdict(self):
        for p, r in ((self.packet,self.response),(self.mixed,self.mixed_response)):
            expected=validate_response(p,r)
            self.assertIsNotNone(expected)
            self.assertEqual(normalize_incident_response(p,r),(expected,[]))
            for form in ("decimal","hash"):
                changed=deepcopy(r)
                for check in changed["alternative_checks"]:
                    i=check["span_id"]
                    check["span_id"]=str(i) if form=="decimal" else p["source_indications"][i-1]["source_span_sha256"]
                before=deepcopy(changed)
                actual,edits=normalize_incident_response(p,changed)
                self.assertEqual(actual,expected)
                self.assertEqual(changed,before)
                self.assertEqual(len(edits),len(changed["alternative_checks"]))
                self.assertFalse(actual["native_acceptance_authorized"])

    def test_invalid_ids_and_semantic_changes_are_not_repaired(self):
        p,r=self.packet,self.response
        for value in ("01","1.0"," 1","span_1","0",True,1.0,"f"*64,None):
            changed=deepcopy(r)
            changed["alternative_checks"][0]["span_id"]=value
            self.assertEqual(normalize_incident_response(p,changed),(None,[]))
        changed=deepcopy(r)
        changed["alternative_checks"][0]["span_id"]="1"
        for edit in ({"material_alternative_present":True},{"packet_id":"old"},
                     {"witness_ids":[]},{"lead_span":None},{"verdict":"refuted"}):
            self.assertEqual(normalize_incident_response(p,changed|edit),(None,[]))
        self.assertEqual(normalize_incident_response(p,r|{"alternative_checks":[]}),(None,[]))
        changed["alternative_checks"]*=2
        self.assertEqual(normalize_incident_response(p,changed),(None,[]))

    def test_duplicate_hash_is_not_an_identity(self):
        # Even if the expected set would make a guess possible, the full
        # catalogue must give exactly one match. No reassigning by order.
        p=deepcopy(self.packet)
        value=p["source_indications"][0]["source_span_sha256"]
        p["source_indications"].append(deepcopy(p["source_indications"][0]))
        changed=deepcopy(self.response)
        changed["alternative_checks"][0]["span_id"]=value
        self.assertEqual(normalize_incident_response(p,changed),(None,[]))

    def gate(self):
        h="synthetic_cause@app/example"
        return {"proposed":h,"conditions":{h:dict.fromkeys("BMLX","supported")},
                "decision":"accept","terminal_status":"resolved_strict",
                "qualification":"strict_global_exclusion","eligible":[h],
                "local_bml_candidates":[h],"next_action":None,
                "material_rivals":[],"conflicting_candidates":[],"unresolved_rivals":[],
                "unbound_known_rivals":[],"coverage_limits":[]}

    def test_program_qualification_needs_no_extra_review_only_when_fresh(self):
        g=self.gate()
        self.assertTrue(strictly_qualified(g))
        self.assertEqual(review_requirement(g,draft_fresh=True),"program_verified_no_review")
        self.assertEqual(review_requirement(g,draft_fresh=False),"redraft")
        self.assertEqual(review_requirement(g,draft_fresh=True,review_state="matched"),"reuse_matched_review")
        for state in ("rejected","invalid","changed"):
            self.assertEqual(review_requirement(g,draft_fresh=True,review_state=state),"hold")

    def test_no_waiver_for_limited_evidence_or_missing_gate_fields(self):
        g=self.gate()
        for edit in ({"qualification":"observable_local_attribution_not_global_exclusion"},
                     {"terminal_status":"resolved_observable_semantic"},
                     {"conditions":{g["proposed"]:dict(B="supported",M="unknown",L="supported",X="supported")}},
                     {"unresolved_rivals":["rival"]},{"unbound_known_rivals":["rival"]},
                     {"material_rivals":["rival"]},{"coverage_limits":["missing"]},
                     {"conflicting_candidates":["rival"]},{"next_action":"read"},
                     {"eligible":["other"]}):
            self.assertFalse(strictly_qualified(g|edit))
            self.assertEqual(review_requirement(g|edit,draft_fresh=True),"review_required")
        del g["coverage_limits"]
        self.assertFalse(strictly_qualified(g))
        self.assertEqual(review_requirement(g|{"decision":"continue"},draft_fresh=True),"investigate")
        self.assertEqual(review_requirement(g|{"decision":"abstain"},draft_fresh=True),"hold")
