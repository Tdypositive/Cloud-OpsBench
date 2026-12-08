"""Regression for the shared contract using genuine domain-validator output."""
import unittest
from copy import deepcopy
from dataclasses import replace
import test_asrs_workload
from asrs_snapshot import evaluate_snapshot_candidates
from asrs_workload import PROTOCOL
from asrs_decision import Finding
from asrs_bounded import bounded_certificate, _domain_certificate
from asrs_proof import normalize_validated_proof, EvidencePattern, receipt_set


class CommonProofTest(unittest.TestCase):
    def setUp(self):
        fixture=test_asrs_workload.WorkloadTest()
        fixture.setUp()
        fixture.append("pods",fixture.name,fixture.running)
        fixture.owners()
        fixture.service(proto="UDP")
        self.candidate,self.info=evaluate_snapshot_candidates(fixture.ledger,
            [{"root_cause":PROTOCOL,"fault_object":"app/app"}],None,{})[0]
        self.certificate=_domain_certificate(self.candidate,self.info)
        self.assertIsNotNone(self.certificate)

    def test_valid_proof_preserves_historical_certificate_and_unknown_x(self):
        proof=normalize_validated_proof(self.candidate,self.info,self.certificate)
        self.assertTrue(proof.locally_sufficient)
        self.assertEqual(proof.global_exclusion,"unknown")
        self.assertEqual(proof.coverage,frozenset({1,2,3,4}))
        self.assertIn(EvidencePattern.CONFIGURATION,proof.patterns)
        self.assertEqual(bounded_certificate(self.candidate,self.info),self.certificate)

    def test_common_contract_rejects_scope_or_receipt_mismatch(self):
        for key,val in (("scope_key",["other"]),("coverage_refs",[]),
                        ("coverage_refs",[True,2,3,4]),("global_exclusion","supported"),
                        ("D_local","unknown"),("domain","unreviewed"),("limits",[])):
            with self.subTest(key=key):
                self.assertIsNone(normalize_validated_proof(self.candidate,self.info,dict(self.certificate,**{key:val})))
        self.assertIsNone(normalize_validated_proof(replace(self.candidate,linkage=Finding()),self.info,self.certificate))

    def test_counterwitness_partition_is_not_vacuously_sufficient(self):
        rival=next(iter(self.certificate["rival_counterwitnesses"]))
        for variant in ("empty","missing","outside_overlap","foreign_receipt"):
            cert=deepcopy(self.certificate)
            if variant=="empty": cert["rival_counterwitnesses"]={}
            elif variant=="missing": cert["rival_counterwitnesses"].pop(rival)
            elif variant=="outside_overlap": cert["outside_domain_causes"]=[rival]
            else: cert["rival_counterwitnesses"][rival]["refs"]=[999]
            self.assertIsNone(normalize_validated_proof(self.candidate,self.info,cert),variant)

    def test_receipt_types_do_not_coerce(self):
        self.assertIsNone(receipt_set([True]))
        self.assertIsNone(receipt_set(["1"]))
        self.assertIsNone(receipt_set([0]))
        self.assertEqual(receipt_set([-1,2]),frozenset({-1,2}))
        self.assertEqual(receipt_set([1,2,2]),frozenset({1,2}))


if __name__=="__main__":
    unittest.main()
