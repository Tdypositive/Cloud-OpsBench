"""Independent review packet integrity; no ground-truth or model access."""
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest

from independent_evidence import capturing_hook, observation_rows, review_packet, export, assess
from run_development import write, read


class IndependentEvidenceTest(unittest.TestCase):
    def test_capture_factory_preserves_real_ledger(self):
        original = SimpleNamespace(ledger="actual")
        factory, captured = capturing_hook(lambda *args, **kwargs: original)
        self.assertIs(factory(1, arg=2), original)
        self.assertEqual(captured, [original])

    def test_observation_provenance_includes_automatic_reads(self):
        raw = "actual response"
        entry = {"step":-1, "tool":"DescribeResource", "args":{"name":"observed"},
                 "status":"observed", "error":None, "observation_sha256":sha256(raw.encode()).hexdigest()}
        ledger = SimpleNamespace(entries=[entry], steps=[SimpleNamespace(observation=raw)])
        self.assertEqual(observation_rows(ledger)[0]["observation"], raw)
        ledger.steps[0].observation = "altered"
        with self.assertRaises(ValueError):
            observation_rows(ledger)

    def test_packet_blinds_arm_and_decision_and_detects_tamper(self):
        with TemporaryDirectory() as directory:
            path = Path(directory)
            raw = "captured evidence"
            digest = sha256(raw.encode()).hexdigest()
            entry = {"step":-1,"tool":"Read","args":{},"status":"observed","error":None,"observation_sha256":digest}
            write(path/"ledger.json",[entry])
            write(path/"trace.json",{"question":"reported symptom","steps":[]})
            write(path/"reviews.json",[{"draft":{"top_3_predictions":[{"fault_object":"app/a","root_cause":"cause"}]}}])
            observed = {"step":-1,"tool":"Read","arguments":{},"status":"observed","error":None,
                        "observation":raw,"observation_sha256":digest}
            write(path/"observations.json",[observed])
            packet, reason = review_packet(path, {"status":"abstain","predictions":[]})
            self.assertIsNone(reason)
            self.assertEqual(packet["candidate"],{"fault_object":"app/a","root_cause":"cause"})
            self.assertNotIn("status",packet)
            self.assertEqual(packet["observations"][0]["ref"],"O001")
            self.assertNotIn("step",packet["observations"][0])
            (path/"observations.json").unlink()
            observed["observation"] = "forged"
            write(path/"observations.json",[observed])
            with self.assertRaises(ValueError):
                review_packet(path, {"status":"abstain","predictions":[]})

    def test_ratings_require_evidence_for_positive_claim_and_keep_missing(self):
        with TemporaryDirectory() as directory:
            path = Path(directory)
            write(path/"review_packets.json",{"packets":[{"review_id":"R1","observations":[{"ref":"O001"}]},
                                                           {"review_id":"R2","observations":[]}]})
            write(path/"private_mapping.json",{"mapping":[
                {"review_id":"R1","arm":"cdea","case":"a","status":"accept"},
                {"review_id":"R2","arm":"cdea","case":"b","status":"accept"}],"missing":[]})
            ratings={"reviews":[{"review_id":"R1","conditions":dict.fromkeys("BMLX","supported"),
                                "references":[],"rationale":"fixture"}]}
            with self.assertRaises(ValueError):
                assess(path,ratings)
            ratings["reviews"][0]["references"]=["O001"]
            scores={"per_case_official_metrics":[{"case":"a","arm":"cdea","metrics":{"JRA":1}}]}
            result=assess(path,ratings,scores)["arms"]["cdea"]
            self.assertEqual(result["correct_and_evidence_qualified"],1)
            self.assertEqual(result["unreviewed_exported_accepts"],1)
            self.assertEqual(result["exported_accepts"],2)


if __name__ == "__main__":
    unittest.main()
