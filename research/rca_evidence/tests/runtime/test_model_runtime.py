"""Regression checks for the extracted model budget and journal."""
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest

import model_runtime as model
from ledger import sha


class ModelRuntimeTests(unittest.TestCase):
    def make(self, directory, completion, control=None):
        sdk = SimpleNamespace(chat=SimpleNamespace(completions=SimpleNamespace(create=completion)))
        state = SimpleNamespace(max_steps=1, finished=False, stop_reason=None)
        return model.BudgetModel(sdk, state, Path(directory) / "model.jsonl", control)

    def test_response_budget_and_journal(self):
        calls = []

        def completion(**kwargs):
            calls.append(kwargs)
            return SimpleNamespace(choices=[SimpleNamespace(message=SimpleNamespace(content="result"),
                                                           finish_reason="stop")],
                                   usage=SimpleNamespace(model_dump=lambda **_: {"prompt_tokens": 7,
                                                                                "completion_tokens": 2}),
                                   id="r1", model="fixture")

        with TemporaryDirectory() as directory:
            m = self.make(directory, completion)
            self.assertEqual(m.generate("question"), {"text": "result", "input_tokens": 7, "output_tokens": 2})
            self.assertEqual(calls[0], dict(model=model.MODEL, messages=[{"role": "user", "content": "question"}],
                                           temperature=model.TEMPERATURE, max_completion_tokens=550,
                                           extra_body={"enable_thinking": False}))
            self.assertEqual(m.records[0]["prompt_sha256"], sha(b"question"))
            self.assertEqual(json.loads(m.journal.read_text()), m.records[0])
            with self.assertRaisesRegex(ValueError, "Model budget exhausted"):
                m.generate("another question")
            self.assertEqual(len(calls), 1)

    def test_failure_is_recorded_and_stops_native_route(self):
        def completion(**kwargs):
            raise RuntimeError("fixture")

        with TemporaryDirectory() as directory:
            m = self.make(directory, completion)
            self.assertEqual(m.generate("question"), {"text": ""})
            self.assertTrue(m.state.finished)
            self.assertEqual(m.state.stop_reason, "run_failure")
            self.assertEqual(m.records[0]["status"], "run_failure")

    def test_control_action_serialization(self):
        calls = []
        payload = {"action": "investigate", "question": "核验"}

        def completion(**kwargs):
            calls.append(kwargs)
            return SimpleNamespace(choices=[SimpleNamespace(message=SimpleNamespace(content=json.dumps(payload)),
                                                           finish_reason="stop")],
                                   usage=None, id="r2", model="fixture")

        with TemporaryDirectory() as directory:
            m = self.make(directory, completion, SimpleNamespace(offers=True))
            text = m.generate("question")["text"]
            self.assertEqual(text, 'Action: PilotInvestigate\nAction Input: {\n  "action": "investigate",\n  "question": "核验"\n}\n')
            self.assertEqual(calls[0]["response_format"], {"type": "json_object"})


if __name__ == "__main__":
    unittest.main()
