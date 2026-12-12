import unittest
from cdea_online_state import OnlineLedger
from semantic_fact_proposals import admit
from semantic_candidate_check import public_catalog, canonical
from test_asrs_code_defect import add,manifest,listing


class CandidateCheckTests(unittest.TestCase):
    def setUp(self):
        self.catalog=public_catalog("- code_busy_loop (Requires Target: APP): loop\n"
                                    "- node_network_delay (Requires Target: NODE): delay",
                                    ["node-a"],["demo","other"],["boutique"])
        self.ledger=OnlineLedger("boutique",candidate_catalog=self.catalog)
        add(self.ledger,"GetSourceCode",{"app_name":"demo","file_path":"main.go"},"func f() { for {} }")
        self.identity="code_busy_loop@app/demo"

    def propose(self,object_name="app/demo",mechanism="code_busy_loop",condition="M",direction="supports"):
        e=self.ledger.entries[0]
        row=dict(object=object_name,mechanism=mechanism,interpretation="candidate only",
                 condition=condition,direction=direction,
                 citations=[dict(ref=e["step"],quote="for {}")])
        p,reason=admit(row,{e["step"]:(e,self.ledger.raw(e["step"]))})
        self.assertIsNone(reason)
        self.ledger.update_semantics([p])
        return p

    def test_public_exact_identity(self):
        self.assertEqual(canonical("app/demo","code_busy_loop",self.catalog),
                         dict(root_cause="code_busy_loop",fault_object="app/demo"))
        for obj,cause in [("demo","code_busy_loop"),("app/unknown","code_busy_loop"),
                          ("node/node-a","code_busy_loop"),("app/demo","busy loop")]:
            self.assertIsNone(canonical(obj,cause,self.catalog))

    def test_candidate_added_without_claim_credit(self):
        p=self.propose()
        s=self.ledger.state
        self.assertIn(self.identity,s["H"])
        self.assertEqual(s["V"][self.identity],dict(B="unknown",M="unknown",L="unknown",X="unknown"))
        self.assertEqual(s["Q"][self.identity]["validator"],"snapshot_code_defect_context")
        h=s["semantic"]["H_proposed"][p["candidate"]]
        self.assertEqual(h["edges"][0]["independent_candidate_check"],"unknown")
        self.assertEqual(h["edges"][0]["semantic_entailment"],"unverified")

    def test_independent_observation_changes_only_binding(self):
        p=self.propose(condition="B")
        add(self.ledger,"GetAppYAML",{"app_name":"demo"},manifest())
        s=self.ledger.state
        self.assertEqual(s["V"][self.identity],dict(B="supported",M="unknown",L="unknown",X="unknown"))
        self.assertEqual(s["Q"][self.identity]["conditions"]["B"]["positive"],[2])
        self.assertIn([self.identity,"B","unknown","supported"],s["P"]["changes"])
        e=s["semantic"]["H_proposed"][p["candidate"]]["edges"][0]
        self.assertEqual(e["independent_candidate_check"],"agrees")
        self.assertEqual(e["semantic_entailment"],"unverified")

    def test_model_disagreement_does_not_refute_verified_binding(self):
        p=self.propose(condition="B",direction="refutes")
        add(self.ledger,"GetAppYAML",{"app_name":"demo"},manifest())
        self.assertEqual(self.ledger.state["V"][self.identity]["B"],"supported")
        e=self.ledger.state["semantic"]["H_proposed"][p["candidate"]]["edges"][0]
        self.assertEqual(e["independent_candidate_check"],"disagrees")

    def test_conflict_is_recomputed_and_candidate_withdrawal(self):
        self.propose()
        add(self.ledger,"GetAppYAML",{"app_name":"demo"},manifest())
        add(self.ledger,"GetAppYAML",{"app_name":"demo"},manifest(namespace="other"))
        self.assertEqual(self.ledger.state["V"][self.identity]["B"],"conflict")
        add(self.ledger,"GetSourceCode",{"app_name":"demo","file_path":"main.go"},"changed")
        self.assertNotIn(self.identity,self.ledger.state["H"])
        self.assertEqual(len(self.ledger.state["semantic"]["quarantined"]),1)
        self.assertIn(self.identity,self.ledger.state["P"]["removed"])

    def test_unmapped_preserved_without_new_verdict(self):
        p=self.propose(mechanism="free-form mechanism")
        s=self.ledger.state
        self.assertNotIn("free-form mechanism@app/demo",s["V"])
        self.assertEqual(s["semantic"]["H_proposed"][p["candidate"]]["canonical_status"],"unmapped")

    def test_model_update_delta_and_no_duplicate_credit(self):
        p=self.propose()
        self.assertIn(self.identity,self.ledger.semantic_updates[-1]["added"])
        self.ledger.update_semantics([p])
        self.assertFalse(self.ledger.semantic_updates[-1]["added"])
        self.assertFalse(self.ledger.semantic_updates[-1]["changes"])
