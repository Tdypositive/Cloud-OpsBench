"""The joint stop gate must not accept an unbound synthetic draft."""
import contextlib
import io
from types import SimpleNamespace as NS
from native_main_experiment import ROOT,arm_path,arm_record,write_execution
from route_cdea_paired_preflight import SETTINGS
from paired_cdea_execution_preflight import reply_fixture
ARMS=("native_cdea","native_cdea_asrs")
def smoke(plan,out):
    from openai.types.chat import ChatCompletion
    from native_treatment import execute as treatment
    assert plan["arms"]==list(ARMS) and len(plan["assignments"])==2
    counters=[]
    for assignment in plan["assignments"]:
        case=assignment["case"]
        for arm in assignment["arms"]:
            calls=[]
            def fake(**request):
                assert request["model"]==plan["model"] and request["temperature"]==plan["temperature"]
                assert request["max_tokens"]==SETTINGS["diagnostic_tokens"]
                calls.append(True)
                return ChatCompletion.model_validate(reply_fixture())
            sdk=NS(chat=NS(completions=NS(create=fake)))
            path=arm_path(out,case,arm)
            with contextlib.redirect_stdout(io.StringIO()):
                combined=arm=="native_cdea_asrs"
                treatment(ROOT,case,path,cdea=True,asrs=combined,settings=SETTINGS,model=plan["model"],
                          temperature=plan["temperature"],qwen=False,sdk=sdk,stateful_cdea=True,
                          shared_output_protocol=True,best_effort=combined,adaptive_review=combined,
                          joint_review=combined,bounded_code_review=combined,selective_review=combined)
            write_execution(path,arm,plan,0.0,fixture=True)
            result=arm_record(path,case,arm,plan,allow_fixture=True)
            assert result["model_calls"]==len(calls)==1
            assert result["status"]==("abstain" if combined else "accept")
            assert ("asrs_policy_version" in result)==combined
            counters.append(dict(case=case,arm=arm,offline_fixture_calls=len(calls),unjustified_draft_blocked=combined))
    return counters
