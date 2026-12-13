"""Label-free, offline stopping-opportunity audit on an identical native prefix."""
from contextlib import redirect_stdout
import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
from types import SimpleNamespace as NS

from openai.types.chat import ChatCompletion
from native_treatment import execute
from overnight_creation_prefix import CASES, per_case, sig
from overnight_prefix_probe import (ROOT, SETTINGS, install_denials,
                                    read, reply_fixture, run)


def draft(lead,alternates):
    choices=[lead]+[h for h in alternates if h!=lead]
    assert len(set(choices))==len(choices) and len(choices)>=3
    cases=[]
    for rank,h in enumerate(choices[:3],1):
        cause,_,obj=h.partition("@")
        assert cause and obj
        cases.append(dict(rank=rank,root_cause=cause,fault_object=obj))
    return "Thought: Offline threshold fixture.\nAction: Submit\nAction Input: "+json.dumps(
        dict(key_evidence_summary="Offline observed-controller contrast only.",top_3_predictions=cases))


def evaluate(out,case,prefix,main,asrs):
    requests=[]
    reviews=[]
    def model(**kw):
        assert kw["temperature"]==0.0 and kw["model"]=="qwen3.8-flash"
        limit=kw.get("max_tokens",kw.get("max_completion_tokens"))
        assert limit in (4096,16384)
        r=reply_fixture()
        if limit==16384:
            assert asrs
            content=kw["messages"][0]["content"]
            assert content not in reviews, "identical review packet repeated"
            reviews.append(content)
            # This is an intentionally invalid review. It can never
            # authorize Submit, upgrade a finding or yield a paid call.
            r["choices"][0]["message"]["content"]="{}"
        else:
            idx=len(requests)
            assert idx<len(prefix)+len(main)+4, "unexpected diagnosis repetition"
            requests.append(True)
            responses=prefix+main
            r["choices"][0]["message"]["content"]=responses[min(idx,len(responses)-1)]
        return ChatCompletion.model_validate(r)
    sdk=NS(chat=NS(completions=NS(create=model)))
    with (out.parent/"worker.private").open("a") as private,redirect_stdout(private):
        execute(ROOT,case,out,cdea=True,asrs=asrs,settings=SETTINGS,model="qwen3.8-flash",
                temperature=0.0,qwen=False,sdk=sdk,stateful_cdea=True,shared_output_protocol=True,
                best_effort=asrs,adaptive_review=asrs,joint_review=asrs,bounded_code_review=asrs,
                selective_review=asrs)
    result=read(out/"result.json")
    events=read(out/"reviews.json")
    steps=read(out/"trace.json")["steps"]
    assert result["model_calls"]==len(requests)+len(reviews)
    assert result["asrs"]==asrs and result["cdea"]
    assert not events or asrs
    assert not any(e.get("asrs_error") for e in events)
    return (result,events,steps,len(reviews))


def verify(tmp,case):
    whole,prior=per_case(case)
    prefix=whole[:2]
    prompts, steps, entries, online, advice=run(tmp/"scope",case,prefix)
    vals=online["state"]["V"]
    scoped=[h for h,v in vals.items() if all(v[k]=="supported" for k in "BML")]
    assert len(scoped)==1
    lead=scoped[0]
    tail=[h for h in vals if h!=lead]
    account=[h for h in tail if h.startswith("missing_service_account@")]
    assert len(account)==1
    wrong=account[0]
    # Freeze precisely the same diagnostic body in each arm. The first
    # accepted report stops earlier by definition; unrequested rewrites are
    # detected by comparing terminal predictions and execution events.
    for label,body in [("supported",[draft(lead,tail)]),
                       ("unestablished_account",[draft(wrong,[h for h in [lead]+tail if h!=wrong]),draft(lead,tail)])]:
        base,none,native,zero=evaluate(tmp/("cdea"+label),case,prefix,body,False)
        joint,events,joined,reviews=evaluate(tmp/("combo"+label),case,prefix,body,True)
        assert sig(native,2)==sig(joined,2)==sig(steps,2), "changed native observation prefix"
        assert base["status"]=="accept" and not zero and not none and events
        proposed=lead if label=="supported" else wrong
        assert base["predictions"][0]["root_cause"]+"@"+base["predictions"][0]["fault_object"]==proposed
        decisions=[]
        for event in events:
            a=event.get("asrs_decision") or {}
            decisions.append(dict(decision=event.get("decision"),qualifies=event.get("verification"),
                phase=event.get("review_phase"),semantic_review_model_calls=event.get("semantic_review_model_calls"),
                terminal_status=a.get("terminal_status"),reason=a.get("reason"),
                followups=len(event.get("strict_followups",[]))))
        predicted=joint.get("predictions") or []
        correct_identity=bool(predicted and predicted[0]["root_cause"]+"@"+predicted[0]["fault_object"]==lead)
        if label=="unestablished_account":
            assert not (predicted and predicted[0]["root_cause"]+"@"+predicted[0]["fault_object"]==wrong)
        print("ASRS_NATIVE_OPPORTUNITY "+json.dumps(dict(case=case,fixture=label,old_local_account_rows=prior,
            status=joint["status"],baseline_status=base["status"],identical_native_input_prefix=True,
            submitted_locally_supported_draft=correct_identity,decisions=decisions,local_review_fixtures=reviews,
            asrs_retries=0,provider_calls=0,label_reads=0,official_scores=False)),flush=True)


if __name__=="__main__":
    install_denials(ROOT)
    try:
        for case in CASES:
            with TemporaryDirectory() as folder:
                verify(Path(folder),case)
    except Exception as exc:
        import traceback
        where=[(Path(f.filename).name,f.lineno) for f in traceback.extract_tb(exc.__traceback__)]
        sys.exit("JOINT_OPPORTUNITY_ERROR "+type(exc).__name__+" "+str(where))
