import json
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest

from diagnostic_progress import assess, progress_mode, current_mode, MARKER
from model_runtime import BudgetModel
from ledger import sha

PROMPT = "## Previous Steps\nsteps\n## Current Case\nquestion\n## Output Protocol\nAction"


def step(name="DescribeResource", args=None, kind="invalid", observation=None, error="rejected"):
    return SimpleNamespace(action_name=name, action_input=args if args is not None else {"resource_type":"node","name":"example"},
                           action_type=kind, observation=observation, error=error)


class DiagnosticProgressTests(unittest.TestCase):
    def test_alias_repeated_failed_requests(self):
        rows = [step(), step(args={"resource_type":"nodes","name":"example","namespace":"ignored"})]
        self.assertEqual(assess(rows)["reason"], "repeated_request_without_new_receipt")
        self.assertEqual(assess(rows)["attempts"], 2)

    def test_distinct_scope_not_repeat(self):
        self.assertIsNone(assess([step(), step(args={"resource_type":"node","name":"another"})]))

    def test_new_observation_resets_streak(self):
        rows = [step(), step(), step(kind="tool", observation="different receipt", error=None), step()]
        self.assertIsNone(assess(rows))
        self.assertIsNotNone(assess(rows + [step()]))

    def test_identical_receipt_is_not_new(self):
        read = step(kind="tool", observation="receipt", error=None)
        self.assertIsNone(assess([read, read]))
        self.assertIsNotNone(assess([read, read, read]))

    def test_alternating_requests_detect_cycle(self):
        a, b = step(), step(args={"resource_type":"node","name":"another"})
        self.assertEqual(assess([a,b,a])["attempts"], 2)

    def test_internal_action_and_submit_boundary(self):
        self.assertIsNone(assess([step(),step(),step(kind="internal"),step()]))
        self.assertIsNone(assess([step(),step(),step(name="Submit"),step(),step()]))

    def test_repeated_internal_symptom_selection_detected_without_tool_execution(self):
        from diagnostic_progress import guidance
        a=step(name="SelectSymptom",args={"symptom_id":"first"},kind="internal",
               error=None,observation="selected")
        b=step(name="SelectSymptom",args={"symptom_id":"second"},kind="internal",
               error=None,observation="selected")
        self.assertIsNone(assess([a,b]))
        event=assess([a,b,a])
        self.assertEqual(event["reason"],"repeated_internal_action_without_new_receipt")
        self.assertEqual(event["attempts"],2)
        self.assertIn("not a tool observation",guidance(PROMPT,event))
        receipt=step(kind="tool",observation="new evidence",error=None)
        self.assertIsNone(assess([a,a,receipt,a]))
        self.assertEqual(assess([a,a,receipt,a,a])["attempts"],2)
        self.assertIsNone(assess([a,a,step(name="Submit"),a,a]))

    def test_malformed_output_is_separate(self):
        malformed = step(name=None)
        self.assertEqual(assess([malformed,malformed])["reason"], "repeated_unparsed_output")

    def test_model_shadow_and_guidance_are_scoped(self):
        for mode in ("off","shadow","guidance"):
            with self.subTest(mode=mode), TemporaryDirectory() as folder:
                seen = []
                def completion(**kwargs):
                    seen.append(kwargs["messages"][0]["content"])
                    return SimpleNamespace(choices=[SimpleNamespace(message=SimpleNamespace(content="fixture"),finish_reason="stop")],
                                           usage=None,id="fixture",model="fixture")
                sdk=SimpleNamespace(chat=SimpleNamespace(completions=SimpleNamespace(create=completion)))
                state=SimpleNamespace(max_steps=5,history=[step(),step()])
                runner=BudgetModel(sdk,state,Path(folder)/"model.jsonl")
                with progress_mode(mode):
                    runner.generate(PROMPT)
                    runner.generate("Numbered independent review")
                    runner.generate(PROMPT)
                self.assertEqual(current_mode(),"off")
                self.assertEqual(MARKER in seen[0],mode=="guidance")
                self.assertEqual(seen[1],"Numbered independent review")
                self.assertEqual(seen[2],PROMPT)
                self.assertEqual("progress_recovery" in runner.records[0],mode!="off")
                self.assertNotIn("progress_recovery",runner.records[1])
                self.assertEqual(runner.records[0]["prompt_sha256"],sha(seen[0].encode()))
                self.assertEqual(len(runner.records),3)

    def test_exception_restores_context(self):
        with self.assertRaises(RuntimeError):
            with progress_mode("guidance"):
                raise RuntimeError("fixture")
        self.assertEqual(current_mode(),"off")
