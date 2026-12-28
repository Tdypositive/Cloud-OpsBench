"""Generic H0 Submit/stop-contract fixtures, with synthetic gate inputs."""
from dataclasses import replace
import json
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
from types import SimpleNamespace as NS
import unittest

from asrs_stop import choose,Action
from native_baseline import ROOT,native_module


def exercise():
    native=native_module(ROOT)
    from harness.hooks import HarnessHooks
    from runtime.core import OutputParser
    payload=dict(key_evidence_summary="synthetic evidence summary",top_3_predictions=[
        dict(rank=i,root_cause=c,fault_object="app/fixture-target")
        for i,c in enumerate(("cause_alpha","cause_beta","cause_gamma"),1)])
    results={}
    for variant in ("qualified","stale","packet_changed","invalid_review","unqualified","malformed_submit"):
        submitted=payload if variant!="malformed_submit" else dict(payload,top_3_predictions=payload["top_3_predictions"][:2])
        gate=dict(decision="accept",terminal_status="resolved_local",reason="synthetic_qualified")
        if variant=="unqualified":
            gate=dict(decision="abstain",terminal_status="stalled",reason="insufficient_evidence")
        review={"packet_changed":"changed","invalid_review":"invalid"}.get(variant,"matched")
        events=[]
        class GateFixture(HarnessHooks):
            def after_action(self,state,step):
                if step.action_type!="submit" or step.error:
                    return step
                action=choose(gate,remaining_tools=1,remaining_models=2,
                              draft_fresh=variant!="stale",review_state=review)
                events.append(dict(native_draft=step.action_input,transition=action.action.value))
                if action.action==Action.ACCEPT:
                    return step
                return replace(step,action_type="internal",action_name="ReviewSubmission",
                               final_answer=None,error="synthetic gate blocked terminal action")
        with TemporaryDirectory() as dest:
            path=Path(dest)
            trace=native.TraceLogger(path)
            initial=native.init_case_state(case_id="fixture",system_name="boutique",question="synthetic symptom",max_steps=1)
            text="Thought: Synthetic input.\nAction: Submit\nAction Input: "+json.dumps(submitted)
            runner=NS(generate=lambda _:dict(text=text))
            state=native.CloudOpsHarness(NS(build=lambda _: "fixture"),runner,OutputParser(),NS(),trace,NS(),hooks=GateFixture()).run_case(initial)
            disk=json.loads((path/"fixture.json").read_text())
            ok=variant=="qualified"
            assert (state.stop_reason=="submit")==ok and (disk["stop_reason"]=="submit")==ok
            if ok:
                assert not disk["steps"][-1]["error"] and disk["steps"][-1]["action_type"]=="submit"
                assert json.loads(state.final_answer)==payload and json.loads(disk["final_answer"])==payload
            else:
                assert disk["final_answer"] is None and state.final_answer is None
            if variant!="malformed_submit":
                assert events[0]["native_draft"]==payload
            else:
                assert not events and disk["steps"][-1]["error"]
            results[variant]=ok
    return results


class NativeSubmitBoundaryTest(unittest.TestCase):
    def test_unmodified_harness_records_only_qualified_fresh_valid_submit(self):
        # Separate child avoids native/archive import name collisions. All
        # model replies and independent gate inputs are local test fixtures.
        result=subprocess.run([sys.executable,__file__,"--fixture"],
                              capture_output=True,text=True,check=True)
        self.assertEqual(json.loads(result.stdout),dict(qualified=True,stale=False,
            packet_changed=False,invalid_review=False,unqualified=False,malformed_submit=False))


if __name__=="__main__":
    if sys.argv[1:]==["--fixture"]:
        print(json.dumps(exercise()))
    else:
        unittest.main()
