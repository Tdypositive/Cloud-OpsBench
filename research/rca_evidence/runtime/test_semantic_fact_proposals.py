import hashlib
import json
import unittest

from semantic_fact_proposals import (MARKER, admit, candidate_view,
    evaluate_thought, four_value, parse_thought)


def source(ref, raw, status="observed"):
    return ({"step":ref, "tool":"Read", "args":{"object":"demo"},
        "status":status, "observation_sha256":hashlib.sha256(raw.encode()).hexdigest()}, raw)


def proposal(ref=2, quote="timeout = 100"):
    return {"object":"demo", "mechanism":"request timeout",
            "interpretation":"The displayed setting may constrain the request.",
            "condition":"M", "direction":"supports",
            "citations":[{"ref":ref,"quote":quote}]}


class SemanticFactTests(unittest.TestCase):
    def setUp(self):
        self.raw = "request settings:\ntimeout = 100\n"
        self.visible = {2:source(2,self.raw)}

    def test_bound_source_not_semantic_truth(self):
        result, error = admit(proposal(), self.visible)
        self.assertIsNone(error)
        c = result["citations"][0]
        self.assertEqual(self.raw[c["start"]:c["end"]], c["quote"])
        self.assertEqual(c["ref"], 2)
        self.assertEqual(result["status"], "citation_bound_semantics_unverified")
        self.assertEqual(set(next(iter(candidate_view([result]).values()))["verdicts"].values()), {"unknown"})

    def test_no_future_or_unavailable_receipts(self):
        self.assertEqual(admit(proposal(3), self.visible)[1], "unbound_citation")
        self.assertEqual(admit(proposal(), {2:source(2,self.raw,"error")})[1], "unbound_citation")

    def test_fabrication_and_ambiguous_span(self):
        self.assertEqual(admit(proposal(quote="timeout = 900"), self.visible)[1], "unbound_citation")
        self.assertEqual(admit(proposal(), {2:source(2,self.raw+self.raw)})[1], "unbound_citation")

    def test_hash_tampering_and_wrong_ref(self):
        entry, raw = self.visible[2]
        self.assertEqual(admit(proposal(), {2:(dict(entry,observation_sha256="bad"),raw)})[1], "unbound_citation")
        self.assertEqual(admit(proposal(), {2:source(4,self.raw)})[1], "unbound_citation")

    def test_repeat_and_automatic_ref(self):
        p=proposal()
        p["citations"].append({"ref":-1,"quote":"timeout = 100"})
        result, error=admit(p,self.visible | {-1:source(-1,self.raw)})
        self.assertIsNone(error)
        self.assertEqual(len(result["source_hashes"]),1)
        self.assertEqual(len(result["citations"]),2)

    def test_model_cannot_assign_verdict(self):
        p=proposal()
        p["verdict"]="supported"
        self.assertEqual(admit(p,self.visible)[1],"invalid_schema")
        p=proposal()
        p["condition"]="X"
        result,_=admit(p,self.visible)
        self.assertEqual(candidate_view([result])[result["candidate"]]["verdicts"]["X"],"unknown")

    def test_optional_protocol_and_invalid_proposals(self):
        self.assertEqual(parse_thought("The code seems suspicious."),[])
        self.assertEqual(parse_thought(MARKER+"{bad"),[])
        self.assertEqual(parse_thought(MARKER+"[]\n"+MARKER+"[]"),[])
        text="Reasoning.\n"+MARKER+json.dumps([proposal(),proposal(3)])
        result=evaluate_thought(text,self.visible)
        self.assertEqual(len(result["proposals"]),1)
        self.assertEqual(result["rejected"],["unbound_citation"])

    def test_four_value_and_retraction(self):
        self.assertEqual(four_value(False,False),"unknown")
        self.assertEqual(four_value(True,False),"supported")
        self.assertEqual(four_value(False,True),"refuted")
        self.assertEqual(four_value(True,True),"conflict")
        self.assertEqual(four_value(False,True),"refuted")

    def test_claim_conflict_remains_tentative(self):
        a,_=admit(proposal(),self.visible)
        p=proposal()
        p["direction"]="refutes"
        b,_=admit(p,self.visible)
        h=candidate_view([a,b,a])[a["candidate"]]
        self.assertEqual(len(h["edges"]),2)
        self.assertEqual(h["verdicts"]["M"],"unknown")


if __name__ == "__main__":
    unittest.main()


class SemanticProtocolTests(unittest.TestCase):
    def test_distinguishes_omission_and_empty(self):
        from semantic_fact_proposals import parse_protocol
        self.assertEqual(parse_protocol("ordinary reasoning"),("omitted",[]))
        self.assertEqual(parse_protocol(MARKER+"[]"),("explicit_empty",[]))

    def test_distinguishes_malformed_blocks(self):
        from semantic_fact_proposals import parse_protocol
        self.assertEqual(parse_protocol(MARKER+"{"),("invalid_json",[]))
        self.assertEqual(parse_protocol(MARKER+"{}"),("invalid_container",[]))
        self.assertEqual(parse_protocol(MARKER+"[]\n"+MARKER+"[]"),("duplicate_blocks",[]))

    def test_no_repair_of_free_text_condition(self):
        row=proposal()
        row["condition"]="This mechanism may explain the observed abnormal behavior."
        result=evaluate_thought(MARKER+json.dumps([row]),{2:source(2,"timeout = 100")})
        self.assertEqual(result["proposals"],[])
        self.assertEqual(result["rejected"],["invalid_relation"])
