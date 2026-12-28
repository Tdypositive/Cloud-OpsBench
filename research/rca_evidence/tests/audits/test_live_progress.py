import json
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from live_progress import snapshot

class ProgressTest(unittest.TestCase):
    def test_live_counts_and_complete_lines(self):
        with TemporaryDirectory() as tmp:
            root=Path(tmp)
            case="boutique/codedefect/1"
            arm="native_asrs"
            plan={"assignments":[{"case":case,"arms":[arm]}]}
            log=root/"execution_events.jsonl"
            log.write_text(json.dumps({"event":"started","case":case,"arm":arm})+"\n")
            folder=root/case/arm
            folder.mkdir(parents=True)
            journal=folder/"model.jsonl"
            journal.write_text(json.dumps({"round":1,"prompt":"PRIVATE_TEST_VALUE",
                "usage":{"prompt_tokens":20,"completion_tokens":10}})+"\n"+'{"round":2')
            events,h=snapshot(plan,root)
            self.assertEqual(h["recorded_model_requests"],1)
            self.assertEqual(h["known_tokens"],30)
            self.assertNotIn("PRIVATE_TEST_VALUE",json.dumps([events,h]))
            with journal.open("a") as f:
                f.write(',"usage":null}\n')
            events,h=snapshot(plan,root)
            self.assertEqual(h["recorded_model_requests"],2)
            self.assertEqual(h["usage_missing_requests"],1)
            with log.open("a") as f:
                f.write(json.dumps({"event":"completed","case":case,"arm":arm,
                    "status":"accept","model_calls":2,"tools":1})+"\n")
            events,h=snapshot(plan,root)
            self.assertEqual(h["completed_runs"],1)
            self.assertEqual(events[-1]["tools"],1)

    def test_filters_unplanned_events_and_nonstandard_status(self):
        with TemporaryDirectory() as tmp:
            root=Path(tmp)
            case="boutique/performance/2"
            arm="native_baseline"
            plan={"assignments":[{"case":case,"arms":[arm]}]}
            rows=[
                {"event":"started","case":"PRIVATE_TEST_VALUE","arm":arm},
                {"event":"started","case":case,"arm":arm},
                {"event":"completed","case":case,"arm":arm,"status":"PRIVATE_TEST_VALUE",
                    "model_calls":"PRIVATE_TEST_VALUE","tools":0}]
            (root/"execution_events.jsonl").write_text("\n".join(map(json.dumps,rows))+"\n")
            events,h=snapshot(plan,root)
            self.assertEqual(len(events),2)
            self.assertEqual(events[-1]["status"],"other")
            self.assertIsNone(events[-1]["model_calls"])
            self.assertNotIn("PRIVATE_TEST_VALUE",json.dumps([events,h]))

if __name__=="__main__":
    unittest.main()
