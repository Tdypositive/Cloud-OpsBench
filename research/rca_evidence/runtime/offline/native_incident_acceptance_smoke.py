"""Offline native Submit-to-stop fixture on archived tool actions.

Only model responses are scripted. Native tool registry, evidence acquisition,
ASRS gate, review parsing, accounting and official-result contract run normally.
No semantic accuracy claim, no provider call, no evaluation-label access.
"""
import json
import os
import sys
from pathlib import Path
from types import SimpleNamespace
from tempfile import TemporaryDirectory
from hashlib import sha256
from native_baseline import ROOT
from native_treatment import execute
from diagnostic_isolation_probe import metadata_canary,guarded_completion,verify_isolation
from native_main_experiment import make_plan,write_execution,arm_record
from incident_path_witness import request_rows
from asrs_incident_bounded_review import QUALIFICATION

def main():
    path=Path(sys.argv[1])
    mode=sys.argv[2]
    joint=os.environ.get("RCA_NATIVE_JOINT_INCIDENT_FIXTURE")=="1"
    assert mode in {"supported","undetermined","final_rejected","final_invalid"}
    read=lambda name:json.loads((path/name).read_text())
    case=read("result.json")["case"]
    old=read("reviews.json")[-1]
    draft=old["draft"]
    observations=read("observations.json")
    target=old["lead_candidate"]["fault_object"].removeprefix("app/")
    source=old["performance_semantic_shadow"]
    assert source["status"]=="structurally_valid_source_hypothesis"
    # Bind scripted source spans to archived observations, never answer labels.
    by_ref={r["step"]:r for r in observations}
    indications={by_ref[r["ref"]]["arguments"]["file_path"]:r for r in source["code_indications"]}
    all_indications={}
    for r in source["code_indications"]:
        all_indications.setdefault(by_ref[r["ref"]]["arguments"]["file_path"],[]).append(r)
    entries=sorted({a["entry_service"] for o in observations if o["tool"]=="GetAlerts"
                    for a in request_rows(o["observation"]) if a["entry_service"]!=target})
    assert entries
    actions=[(o["tool"],o["arguments"]) for o in observations]
    existing={(t,json.dumps(a,sort_keys=True)) for t,a in actions}
    for app in entries+[target]:
        args={"service_name":app}
        if ("GetServiceDependencies",json.dumps(args,sort_keys=True)) not in existing:
            actions.append(("GetServiceDependencies",args))
    actions.append(("Submit",draft))
    pending=iter(actions)
    kinds=[]
    def complete(**kw):
        prompt=kw["messages"][0]["content"]
        if kw.get("response_format"):
            p=json.loads(prompt.rsplit("\n",1)[-1])
            schema=p.get("schema")
            if schema=="merged_source_incident_v1":
                sctx=p["source_context"]
                files=[]
                for s in sctx["sources"]:
                    i=indications.get(s["path"])
                    if i:
                        assert sha256("\n".join(line for _,line in s["lines"][i["line_start"]-1:i["line_end"]]).encode()).hexdigest()==i["source_span_sha256"]
                    files.append({"ref":s["ref"],"status":"mechanism_indicated" if i else "no_specific_mechanism",
                        "cause":i["cause"] if i else None,"line_start":i["line_start"] if i else None,
                        "line_end":i["line_end"] if i else None,"reason":"Controlled fixture."})
                w=p["incident_path_witnesses"][0]
                assert w["target"]==target
                answer={"packet_id":p["packet_id"],"source":{"packet_id":sctx["packet_id"],"verdict":"undetermined",
                    "selected_cause":None,"effect_id":None,"effect_quote":None,"files":files,"rationale":"Controlled fixture."},
                    "verdict":"incident_association_supported","witness_ids":[w["witness_id"]],
                    "material_alternative_present":False,"rationale":"Controlled fixture."}
                if mode=="undetermined":
                    answer.update(verdict="undetermined",witness_ids=[])
                kinds.append("merged")
            elif schema=="code_source_hypothesis_v1":
                files=[]
                for s in p["sources"]:
                    rows=all_indications.get(s["path"],[None]) if joint else [indications.get(s["path"])]
                    for i in rows:
                        if i:
                            assert sha256("\n".join(line for _,line in s["lines"][i["line_start"]-1:i["line_end"]]).encode()).hexdigest()==i["source_span_sha256"]
                        files.append({"ref":s["ref"],"status":"mechanism_indicated" if i else "no_specific_mechanism",
                                      "cause":i["cause"] if i else None,"line_start":i["line_start"] if i else None,
                                      "line_end":i["line_end"] if i else None,"reason":"Controlled fixture."})
                answer={"packet_id":p["packet_id"],"verdict":"undetermined","selected_cause":None,
                        "effect_id":None,"effect_quote":None,"files":files,"rationale":"Controlled fixture."}
                kinds.append("source")
            elif schema=="joint_incident_final_review_v1":
                assert joint
                from asrs_incident_bounded_review import other_indications
                inc=p["incident"]
                w=inc["incident_path_witnesses"][0]
                assert w["target"]==target
                sub={"packet_id":inc["packet_id"],"verdict":"incident_association_supported",
                    "witness_ids":[w["witness_id"]],"material_alternative_present":False,"rationale":"Controlled fixture."}
                others=other_indications(inc)
                if others:
                    sub["alternative_checks"]=[{"span_id":str(i),"witness_id":w["witness_id"],"reason":"Controlled comparison."} for i in others]
                if mode=="undetermined":
                    sub.update(verdict="undetermined",witness_ids=[])
                    if others:sub["alternative_checks"]=[]
                ctx=p["final_context"]
                ids=[v["id"] for row in ctx["observations"] if row["status"]=="observed" for v in row["spans"]]
                other=next(c["id"] for c in ctx["candidates"] if c["id"]!=ctx["lead"])
                final={"candidate_id":other if mode=="final_rejected" else ctx["lead"],
                    "verdict":"insufficient" if mode=="final_invalid" else "supported","evidence_ids":ids[:3]}
                answer={"packet_id":p["packet_id"],"incident":sub,"final":final}
                kinds.append("joint")
            elif schema=="bounded_incident_review_v3":
                assert p["source_context"]["packet_id"]==p["source_packet_id"]
                w=p["incident_path_witnesses"][0]
                assert w["target"]==target
                answer={"packet_id":p["packet_id"],"verdict":"incident_association_supported",
                    "witness_ids":[w["witness_id"]],"material_alternative_present":False,
                    "rationale":"Controlled fixture, not a causal assessment."}
                if mode=="undetermined":
                    answer.update(verdict="undetermined",witness_ids=[])
                kinds.append("incident")
            else:
                assert "packet_id" not in p, "Unexpected comparison schema"
                assert p.get("schema")=="focused_numbered_review_v1"
                ids=[s["id"] for r in p["observations"] if r["status"]=="observed" for s in r["spans"]]
                answer={"candidate_id":"C2" if mode=="final_rejected" else "C1",
                        "verdict":"insufficient" if mode=="final_invalid" else "supported",
                        "evidence_ids":ids[:3]}
                kinds.append("numbered")
            content=json.dumps(answer)
        else:
            action,args=next(pending)
            content="Thought: Controlled integration fixture.\nAction: "+action+"\nAction Input: "+json.dumps(args)
            kinds.append("diagnostic")
        return SimpleNamespace(choices=[SimpleNamespace(message=SimpleNamespace(content=content),finish_reason="stop")],
            usage=SimpleNamespace(prompt_tokens=10,completion_tokens=5,
                model_dump=lambda **_:{"prompt_tokens":10,"completion_tokens":5}),model="fixture",id="fixture")
    with TemporaryDirectory() as tmp,metadata_canary(ROOT/"benchmark"/case) as isolation:
        sdk=SimpleNamespace(chat=SimpleNamespace(completions=SimpleNamespace(create=guarded_completion(complete,isolation))))
        out=Path(tmp)/"arm"
        settings={"tools":200,"models":200,"diagnostic_tokens":4096,"review_tokens":16384}
        result=execute(ROOT,case,out,cdea=False,asrs=True,settings=settings,model="fixture",
                       temperature=0,qwen=False,sdk=sdk,best_effort=joint,adaptive_review=joint,joint_review=joint)
        verify_isolation(isolation)
        events=json.loads((out/"reviews.json").read_text())
        terminal=events[-1]
        expected="accept" if mode=="supported" else "format_incomplete" if mode=="final_invalid" else "abstain"
        print(json.dumps({"incident_submit_smoke":{"mode":mode,"actual_status":result["status"],
            "expected_status":expected,"source_requests":kinds.count("source"),
            "incident_requests":kinds.count("incident"),"merged_requests":kinds.count("merged"),"numbered_requests":kinds.count("numbered"),"joint_requests":kinds.count("joint"),
            "phase":terminal.get("review_phase"),"reason":terminal.get("reason"),
            "gate_reason":terminal.get("asrs_decision",{}).get("reason"),
            "native_conditions":terminal.get("asrs_decision",{}).get("conditions",{}).get(
                terminal.get("asrs_decision",{}).get("proposed")),
            "automatic_reads":sum(e["step"]<0 for e in json.loads((out/"ledger.json").read_text())),
            "new_model_requests":0}},sort_keys=True),flush=True)
        assert result["status"]==expected
        assert kinds.count("merged")==0
        assert kinds.count("source")==1
        assert kinds.count("incident")==int(not joint)
        assert kinds.count("joint")==int(joint)
        assert kinds.count("numbered")==int(not joint and mode!="undetermined")
        assert not any(e.get("strict_followups") for e in events)
        if mode=="final_rejected":
            assert terminal.get("asrs_decision",{}).get("reason")==("joint_review_not_qualified" if joint else "review_guard")
        if mode=="final_invalid":
            assert terminal.get("asrs_decision",{}).get("reason")==("semantic_review_invalid_response" if joint else "numbered_review_unvalidated")
        if expected=="accept":
            assert terminal.get("verification")==QUALIFICATION
        plan=make_plan(ROOT,[case],cohort_digest=None,model="fixture",temperature=0,qwen=False,
                       settings=settings,seed=20261211,shared_output_protocol=True,ranked_asrs=joint,adaptive_asrs=joint,joint_asrs=joint)
        write_execution(out,"native_asrs",plan,0,fixture=True)
        assert arm_record(out,case,"native_asrs",plan,allow_fixture=True)["status"]==expected

if __name__=="__main__":
    main()
