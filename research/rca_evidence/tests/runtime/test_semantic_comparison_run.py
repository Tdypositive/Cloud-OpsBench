import json
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace

from semantic_comparison_run import execute
from semantic_comparison_cohort import assess_responses, load
import test_semantic_comparison_cohort


class SemanticComparisonRunTest(unittest.TestCase):
    def test_explicit_cap_and_failure_accounting(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp)
            cohort=root/"cohort"
            cohort.mkdir()
            _,manifest,bundle=test_semantic_comparison_cohort.SemanticComparisonCohortTest().fixture(cohort)
            ids=[i["item_id"] for i in manifest["items"]]
            calls=[]
            def completion(**kwargs):
                prompt=kwargs["messages"][0]["content"]
                packet=json.loads(prompt.rsplit("\n",1)[-1])
                self.assertNotIn("case",packet)
                self.assertNotIn("root_cause",packet)
                self.assertEqual(kwargs["max_completion_tokens"],2048)
                calls.append(packet["packet_id"])
                n=len(calls)
                if n==3:
                    raise RuntimeError("fixture provider failure")
                return SimpleNamespace(choices=[SimpleNamespace(message=SimpleNamespace(
                    content=json.dumps(bundle["responses"][ids[0]]) if n==1 else "malformed"),
                    finish_reason="stop")],usage=SimpleNamespace(model_dump=lambda **_:{
                        "prompt_tokens":10,"completion_tokens":5}),model="fixture",id="fixture")
            sdk=SimpleNamespace(chat=SimpleNamespace(completions=SimpleNamespace(create=completion)))
            dest=root/"run"
            args=dict(manifest_id=manifest["manifest_id"],max_requests=3,review_tokens=2048)
            with self.assertRaises(ValueError):
                execute(cohort,dest,sdk,**dict(args,max_requests=2))
            with self.assertRaises(ValueError):
                execute(cohort,dest,sdk,**dict(args,manifest_id="foreign"))
            self.assertFalse(dest.exists())
            self.assertEqual(calls,[])
            report=execute(cohort,dest,sdk,**args)
            self.assertEqual(report["accounting"]["requests"],3)
            self.assertEqual(report["counts"],{"resource_pressure_more_supported":1,
                "invalid_response":1,"run_failure":1})
            rows=assess_responses(cohort,load(dest/"responses.json"))
            self.assertEqual([v for _,v in rows],
                ["resource_pressure_more_supported","invalid_response","missing_response"])
            self.assertEqual(len(calls),3)
            with self.assertRaises(FileExistsError):
                execute(cohort,dest,sdk,**args)
            self.assertEqual(len(calls),3)


if __name__=="__main__":
    unittest.main()
