"""Provider-free test of matched baseline/treatment review and missingness."""
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from hashlib import sha256
from native_independent_evidence import ARMS,CONDITIONS,export,assess,write,read


class NativeIndependentEvidenceTests(unittest.TestCase):
    def test_four_arm_blinding_provenance_and_denominator(self):
        with TemporaryDirectory() as d:
            root=Path(d)
            case="boutique/example/1"
            write(root/"plan.json",{"plan_id":"test","assignments":[{"case":case,"arms":list(ARMS)}]})
            lead={"fault_object":"app/example","root_cause":"test"}
            raw="observed evidence"
            step={"step_id":1,"action_type":"tool","action_name":"Read","action_input":{},
                  "observation":raw,"error":None}
            for arm in ARMS:
                path=root/case/arm
                path.mkdir(parents=True)
                accepted=arm!="native_asrs"
                trace={"question":"symptom","steps":[step],"stop_reason":"submit" if accepted else "abstain",
                       "final_answer":__import__("json").dumps({"top_3_predictions":[lead]}) if accepted else None}
                write(path/"trace.json",trace)
                write(path/"result.json",{"case":case,"status":"accept" if accepted else "abstain",
                                          "predictions":[lead] if accepted else []})
                if arm!="native_baseline":
                    entry={"step":1,"tool":"Read","args":{},"status":"observed","error":None,
                           "observation_sha256":sha256(raw.encode()).hexdigest()}
                    write(path/"ledger.json",[entry])
                    write(path/"observations.json",[dict(step=1,tool="Read",arguments={},status="observed",
                        error=None,observation=raw,observation_sha256=entry["observation_sha256"])])
                    write(path/"reviews.json",[{"draft":{"top_3_predictions":[lead]}}])
            dest=root/"review"
            self.assertEqual(export(root,dest)["exported"],4)
            packets=read(dest/"review_packets.json")["packets"]
            mapping=read(dest/"private_mapping.json")["mapping"]
            for p in packets:
                self.assertEqual(set(p),{"review_id","reported_symptom","candidate","observations"})
                self.assertEqual(p["observations"][0]["observation"],raw)
            rid=next(r["review_id"] for r in mapping if r["arm"]=="native_baseline")
            ratings={"reviews":[{"review_id":rid,"conditions":{k:{"verdict":"supported",
                      "references":["O001"],"rationale":"fixture"} for k in CONDITIONS},"limitations":"local only"}]}
            official={"per_case_metrics":[{"case":case,"arm":a,"metrics":{"JRA":int(a!="native_asrs")}} for a in ARMS]}
            result=assess(dest,ratings,official)["arms"]
            self.assertEqual(result["native_baseline"]["correct_and_qualified_all_planned_lower"],1)
            self.assertEqual(result["native_cdea"]["correct_and_qualified_all_planned_lower"],0)
            self.assertEqual(result["native_cdea"]["correct_and_qualified_all_planned_upper"],1)
            self.assertEqual(result["native_asrs"]["correct_and_qualified_all_planned_upper"],0)
            ratings["reviews"][0]["conditions"]["M"]["references"]=[]
            with self.assertRaises(ValueError):
                assess(dest,ratings,official)
            path=root/case/"native_cdea"/"observations.json"
            rows=read(path)
            rows[0]["observation"]="tampered"
            write(path,rows)
            with self.assertRaises(ValueError):
                export(root,root/"tampered")


if __name__=="__main__":
    unittest.main()
