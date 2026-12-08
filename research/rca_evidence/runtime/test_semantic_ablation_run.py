import json
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace

import httpx
from openai import APIStatusError
from performance_semantic_review import digest
from semantic_comparison_ablation import ARMS, prepare
from semantic_comparison_cohort import write, load
from semantic_comparison_run import verified_attempt_rows
from semantic_ablation_run import run
import test_semantic_comparison_cohort


class PairedRunTest(unittest.TestCase):
    def fixture(self, root):
        cohort=root/"cohort"
        cohort.mkdir()
        _,manifest,_=test_semantic_comparison_cohort.SemanticComparisonCohortTest().fixture(cohort)
        manifest["scope"]="native_observation_cohort_not_agent_trajectory"
        manifest.pop("manifest_id")
        manifest["manifest_id"]=digest(manifest)
        (cohort/"manifest.json").unlink()
        write(cohort/"manifest.json",manifest)
        views=root/"views"
        return cohort,views,prepare(cohort,views)

    def test_rotating_full_run_and_fatal_provider_stop(self):
        for stop in (False,True):
            with tempfile.TemporaryDirectory() as tmp:
                root=Path(tmp)
                cohort,views,design=self.fixture(root)
                calls=[]
                def completion(**kwargs):
                    packet=json.loads(kwargs["messages"][0]["content"].rsplit("\n",1)[-1])
                    calls.append(packet["packet_id"])
                    if stop and len(calls)==2:
                        raise APIStatusError("fixture",response=httpx.Response(429,
                            request=httpx.Request("POST","https://example.test")),body=None)
                    answer={"packet_id":packet["packet_id"],"signal_ref":packet["signal"]["ref"],
                            "verdict":"undetermined","rationale":"Scripted fixture.",
                            "files":[{"ref":s["ref"],"status":"unknown","line_start":None,"line_end":None,
                                "quote":None,"reason":"Scripted fixture."} for s in packet["sources"]]}
                    return SimpleNamespace(choices=[SimpleNamespace(message=SimpleNamespace(content=json.dumps(answer)),
                        finish_reason="stop")],usage=None,model="fixture",id="fixture")
                sdk=SimpleNamespace(chat=SimpleNamespace(completions=SimpleNamespace(create=completion)))
                args=dict(design_id=design["design_id"],max_requests=9,review_tokens=2048)
                output=root/"runs"
                with self.assertRaises(ValueError):
                    run(cohort,views,output,sdk,**dict(args,max_requests=8))
                self.assertFalse(calls)
                result=run(cohort,views,output,sdk,**args)
                events=[json.loads(x) for x in (output/"execution.jsonl").read_text().splitlines()]
                order=[r["arm"] for r in events if r["event"]=="started"]
                self.assertEqual(len(calls),2 if stop else 9)
                self.assertEqual(result["not_attempted"],7 if stop else 0)
                if stop:
                    self.assertEqual(result["provider_stop"]["http_status"],429)
                    self.assertEqual(order,list(ARMS[:2]))
                else:
                    self.assertEqual(order,list(ARMS+ARMS[1:]+ARMS[:1]+ARMS[2:]+ARMS[:2]))
                rows={arm:verified_attempt_rows(views/arm,output/arm) for arm in ARMS}
                if stop:
                    self.assertEqual([v for _,v in rows[ARMS[1]]],
                                     ["api_rejected","not_attempted","not_attempted"])
                else:
                    self.assertTrue(all(v=="undetermined" for values in rows.values() for _,v in values))
                file=output/ARMS[0]/"responses.json"
                bundle=load(file)
                bundle["responses"]={}
                file.unlink()
                write(file,bundle)
                with self.assertRaises(ValueError):
                    verified_attempt_rows(views/ARMS[0],output/ARMS[0])
                with self.assertRaises(FileExistsError):
                    run(cohort,views,output,sdk,**args)
                self.assertEqual(len(calls),2 if stop else 9)


if __name__=="__main__":
    unittest.main()
