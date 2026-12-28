import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from asrs_draft_score import terminal_draft, draft_scores


class DraftScoreTest(unittest.TestCase):
    def fixture(self,status="abstain",cause="fault"):
        pred={"fault_object":"app/demo","root_cause":cause}
        result={"status":status,"predictions":[pred] if status=="accept" else []}
        event={"asrs_policy":"graded_bounded","decision":status,"lead_candidate":pred,
               "draft":{"top_3_predictions":[dict(pred,rank=1)]},
               "asrs_decision":{"decision":status,"proposed":cause+"@app/demo"}}
        return result,[event]

    def test_accept_and_withheld_terminal_draft(self):
        for status in ("accept","abstain"):
            result,events=self.fixture(status)
            self.assertEqual(terminal_draft(result,events),(events[0]["lead_candidate"],None))

    def test_excludes_timeout_stale_and_inconsistent_draft(self):
        result,events=self.fixture()
        self.assertIsNone(terminal_draft(dict(result,status="max_steps"),events)[0])
        self.assertIsNone(terminal_draft(result,[])[0])
        events[0]["decision"]="continue"
        self.assertIsNone(terminal_draft(result,events)[0])
        result,events=self.fixture()
        events[0]["asrs_decision"]["proposed"]="wrong"
        self.assertIsNone(terminal_draft(result,events)[0])
        result,events=self.fixture("accept")
        result["predictions"]=[{"fault_object":"other","root_cause":"fault"}]
        self.assertIsNone(terminal_draft(result,events)[0])

    def test_counts_correct_drafts_without_native_credit(self):
        with TemporaryDirectory() as tmp:
            root=Path(tmp); output=root/"runs"; assignments=[]
            for i,(status,cause) in enumerate((("accept","fault"),("abstain","fault"),("abstain","wrong"),("max_steps","fault")),1):
                case=f"boutique/service/{i}"
                assignments.append({"case":case})
                labels=root/"process-label/boutique/service"/str(i)
                labels.mkdir(parents=True)
                (labels/"milestone.json").write_text("{}")
                dest=output/case/"direct_graded";dest.mkdir(parents=True)
                result,events=self.fixture(status,cause)
                for file,value in (("result.json",result),("reviews.json",events)):
                    (dest/file).write_text(json.dumps(value))
            report=draft_scores(root,output,{"arms":["direct_graded"],"assignments":assignments},
                prediction_scores=lambda preds,gt:{"JRA":float(preds[0]==gt)},
                load_ground_truth=lambda *_:{"root_cause":"fault","fault_object":"app/demo"})
            summary=report["arms"]["direct_graded"]
            self.assertEqual(summary["correct_draft_rejection_rate"],0.5)
            self.assertEqual(summary["rejected_draft_correctness"],0.5)
            self.assertEqual(summary["counts"]["scored"],3)
            self.assertEqual(summary["counts"]["nonterminal_or_budget_status"],1)
            self.assertNotIn("app/demo",json.dumps(report))


if __name__=="__main__":
    unittest.main()
