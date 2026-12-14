from copy import deepcopy
from hashlib import sha256
from types import SimpleNamespace as NS
from unittest import TestCase

from asrs_binding_review_refresh import binding_review_refresh
from asrs_decision import Candidate, Finding

def fixture():
    lead="code_missing_parameter@app/demoservice"
    rival="code_wrong_return@app/demoservice"
    raw="known captured Deployment binding"
    ref=-3
    entry=dict(step=ref,status="observed",tool="DescribeResource",
        args=dict(namespace="team",resource_type="deployments",name="demoservice"),
        observation_sha256=sha256(raw.encode()).hexdigest())
    ledger=NS(entries=[entry],steps=[NS(observation=raw)],namespace="team")
    candidate=Candidate(lead,"snapshot",Finding(frozenset({ref})),Finding(),Finding(),Finding())
    def gate(b):
        return dict(proposed=lead,acceptance_policy="observable_sufficient",
            conditions={c:dict(B=b,M="unknown",L="unknown",X="unknown") for c in (lead,rival)},
            material_rivals=[],conflicting_candidates=[],eligible=[],local_bml_candidates=[],unresolved_rivals=[rival])
    before,after=gate("unknown"),gate("supported")
    return ledger,candidate,dict(validator="snapshot_code_defect_context"),after,[dict(status="read",decision_before=before,receipt=entry)]

class BindingReviewRefreshTests(TestCase):
    def test_binding_only_opens_review_but_not_acceptance(self):
        r=binding_review_refresh(*fixture())
        self.assertEqual(r["ref"],-3)
        self.assertTrue(r["requires_semantic_review"])
        self.assertFalse(r["native_acceptance_authorized"])
    def test_changes_in_mechanism_link_exclusion_or_universe_block(self):
        for axis in "MLX":
            x=fixture()
            x[3]["conditions"][x[1].identity][axis]="supported"
            self.assertIsNone(binding_review_refresh(*x))
        x=fixture()
        x[3]["conditions"]["candidate_other@app/demoservice"]=dict(B="unknown",M="unknown",L="unknown",X="unknown")
        self.assertIsNone(binding_review_refresh(*x))
    def test_other_scope_effect_or_unbound_identity_blocks(self):
        for k,v in (("namespace","other"),("name","other")):
            x=fixture()
            x[4][0]["receipt"]["args"][k]=v
            self.assertIsNone(binding_review_refresh(*x))
        x=fixture()
        x[4][0]["receipt"]["tool"]="GetErrorLogs"
        self.assertIsNone(binding_review_refresh(*x))
        x=fixture()
        x[3]["material_rivals"]=["candidate@app/demoservice"]
        self.assertIsNone(binding_review_refresh(*x))
    def test_receipt_hash_and_freshness_must_match(self):
        x=fixture()
        x[0].steps[0].observation="mutated"
        self.assertIsNone(binding_review_refresh(*x))
        x=fixture()
        x[0].entries.append(deepcopy(x[0].entries[0]))
        self.assertIsNone(binding_review_refresh(*x))
        x=fixture()
        x[4].append(deepcopy(x[4][0]))
        self.assertIsNone(binding_review_refresh(*x))
