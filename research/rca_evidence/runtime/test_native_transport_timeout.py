"""Freeze transport deadline and verify actual worker wiring without dispatch."""
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch, MagicMock
import native_main_experiment as exp

class NativeTransportTimeoutTests(unittest.TestCase):
    def plan(self,timeout=180):
        return exp.make_plan(exp.ROOT,["boutique/codedefect/13"],cohort_digest=None,
            model="fixture",temperature=0,qwen=False,
            settings={"tools":20,"models":20,"diagnostic_tokens":4096,"review_tokens":16384},
            seed=20261210,provider_timeout_seconds=timeout)

    def test_timeout_is_frozen_and_tamper_rejected(self):
        for seconds in (60,180):
            plan=self.plan(seconds)
            self.assertEqual(plan["provider_timeout_seconds"],seconds)
            self.assertEqual(exp.verify_plan(exp.ROOT,plan),plan)
        plan=self.plan()
        plan["provider_timeout_seconds"]=60
        with self.assertRaises(ValueError):
            exp.verify_plan(exp.ROOT,plan)
        for bad in (0,-1,True,1.5):
            with self.assertRaises(ValueError):
                self.plan(bad)

    def test_worker_uses_same_frozen_timeout_in_all_arms(self):
        for seconds in (60,180):
            plan=self.plan(seconds)
            for arm in exp.ARMS:
                with self.subTest(seconds=seconds,arm=arm), TemporaryDirectory() as tmp:
                    sdk=MagicMock()
                    with patch("adapters.model_configuration",return_value=("https://example.invalid/v1","offline")), \
                         patch("native_baseline.execute") as baseline, \
                         patch("native_treatment.execute") as treatment, \
                         patch("openai.OpenAI",return_value=sdk) as transport, \
                         patch.object(exp,"write_execution"):
                        exp.worker(exp.ROOT,plan,"boutique/codedefect/13",arm,Path(tmp),"https://example.invalid/v1")
                        if arm=="native_baseline":
                            self.assertEqual(baseline.call_args.kwargs["provider_timeout_seconds"],seconds)
                            treatment.assert_not_called()
                            transport.assert_not_called()
                        else:
                            self.assertEqual(transport.call_args.kwargs["timeout"],seconds)
                            self.assertEqual(transport.call_args.kwargs["max_retries"],0)
                            self.assertEqual(treatment.call_args.kwargs["settings"]["review_tokens"],16384)
                            baseline.assert_not_called()
                    sdk.chat.completions.create.assert_not_called()

if __name__=="__main__":
    unittest.main()
