"""Real archived semantic disagreement: probe only unused admitted channels.

Read immutable captured snapshot tools, not a new incident or a live model.
Each counterfactual read starts from the same terminal ledger; no invented
returns, no changed historic score, no raw source/logs/prompts in output.
"""
import argparse
from hashlib import sha256
import json
from pathlib import Path
import sys
from types import SimpleNamespace

def read(p):
    return json.loads(p.read_text(encoding="utf-8"))

def main(frozen,current,runs,structural,out):
    sys.path.insert(0,str(current/"research/rca_evidence/runtime"))
    from asrs_code_defect import code_conditions
    from code_semantic_review import prepare_packet,compatible_effect,review_prompt
    from semantic_response_normalization import normalize_code_response
    from asrs_obstacles import code_discrimination,comparison_content
    from advisor_plan import admit_read_batch
    from evidence_ledger import EvidenceLedger
    from native_baseline import native_module
    from diagnostic_isolation_probe import metadata_canary
    native=native_module(frozen)
    rows=[]
    calls=0
    for old in read(structural)["rows"]:
        if old["arm"] not in {"native_asrs","native_cdea_asrs"}:
            continue
        path=runs/old["case"]/old["arm"]
        events=read(path/"reviews.json")
        if not events:
            continue
        e=events[-1]
        review=e.get("performance_semantic_shadow") or {}
        if review.get("status")!="structurally_valid_code_assessment":
            continue
        obs=read(path/"observations.json")
        ns=read(path/"trace.json")["metadata"]["namespace"]
        def ledger():
            l=EvidenceLedger(ns)
            for o in obs:
                assert sha256(o["observation"].encode()).hexdigest()==o["observation_sha256"]
                l.append(SimpleNamespace(step_id=o["step"],action_name=o["tool"],action_input=o["arguments"],
                                         observation=o["observation"],error=o["error"]))
            return l
        l=ledger()
        lead=e["lead_candidate"]
        c,i=code_conditions(l,lead,observable=True)
        p=prepare_packet(l,c,i)["packet"]
        assert p and p["packet_id"]==review["packet_id"]
        journal=[json.loads(line) for line in (path/"model.jsonl").read_text().splitlines()]
        matches=[j for j in journal if j["round"]==review["request_round"]]
        assert len(matches)==1
        req=matches[0]
        assert req["prompt"]==review_prompt(p) and sha256(req["prompt"].encode()).hexdigest()==req["prompt_sha256"]
        checked=normalize_code_response(p,json.loads(req["text"]))
        assert checked and all(review.get(k)==v for k,v in checked.items())
        cause=lead["root_cause"]
        row={"case":old["case"],"arm":old["arm"],"terminal_status":old["status"],
             "verdict":checked["comparative_verdict"],"packet_content":comparison_content(p),
             "matching_indications":[r["source_span_sha256"] for r in checked["code_indications"] if r["cause"]==cause],
             "unknown_files":checked["unknown_source_count"],
             "compatible_effects":sum(compatible_effect(x,cause) for x in p["effects"]),
             "typed_compatible_effects":sum(compatible_effect(x,cause) and bool(x.get("compatible_code_causes")) for x in p["effects"]),
             "validated_effect_citation":checked["effect_ref"] is not None,
             "counterfactual_reads":[]}
        if old["status"]!="accept" and checked["comparative_verdict"]=="undetermined":
            result=read(path/"result.json")
            remaining_models=result["settings"]["models"]-result["model_calls"]
            remaining_tools=result["settings"]["tools"]-result["tools"]
            offer=code_discrimination(l,c,i,review,e["asrs_decision"],e["runtime_plan"],
                                      remaining_models=remaining_models,used=set())
            row["recovery_offered"]=offer is not None
            if offer and remaining_tools>0:
                system,category,_=old["case"].split("/")
                with metadata_canary(frozen/"benchmark"/old["case"]) as guard:
                    registry=native.build_tool_registry(native.create_k8s_tools(str(frozen/"benchmark"/old["case"]),
                                system=system,fault_category=category))
                    executor=native.ToolExecutor(registry)
                    for wire in offer[2]:
                        admitted,rejected=admit_read_batch([wire],l,registry)
                        if not admitted or rejected:
                            continue
                        check,_=next(iter(admitted.values()))
                        ret=executor.execute(check.tool,check.arguments)
                        calls+=1
                        copy=ledger()
                        ref=min([0]+[x["step"] for x in copy.entries])-1
                        copy.append(SimpleNamespace(step_id=ref,action_name=check.tool,action_input=check.arguments,
                                    observation=ret.get("observation"),error=ret.get("error")))
                        fresh,info=code_conditions(copy,lead,observable=True)
                        prepared=prepare_packet(copy,fresh,info)
                        packet=prepared["packet"]
                        row["counterfactual_reads"].append({"tool":check.tool,"return_observed":copy.entries[-1]["status"]=="observed",
                            "after_packet_status":prepared["status"],"comparison_content_changed":packet is not None and comparison_content(p)!=comparison_content(packet),
                            "new_eligible_effects":sum(x["ref"]==ref and x["effect_eligible"] for x in packet["effects"]) if packet else 0,
                            "new_compatible_effects":sum(x["ref"]==ref and compatible_effect(x,cause) for x in packet["effects"]) if packet else 0})
                # This audit intentionally never exercises the model-prompt
                # path. Do not apply a diagnostic-run canary success rule
                # that requires at least one model request.
                assert guard["label_read_attempts"]==guard["canary_leaks"]==guard["prompt_requests"]==0
                row["snapshot_only_isolation_checked"]=True
        rows.append(row)
        print(json.dumps({"twelfth_disagreement_feasibility":row},sort_keys=True))
    pairs=[]
    for case in sorted({r["case"] for r in rows}):
        a=next((r for r in rows if r["case"]==case and r["arm"]=="native_asrs"),None)
        b=next((r for r in rows if r["case"]==case and r["arm"]=="native_cdea_asrs"),None)
        if a and b:
            pair={"case":case,"same_comparison_content":a["packet_content"]==b["packet_content"],
                  "same_matching_source_spans":sorted(a["matching_indications"])==sorted(b["matching_indications"]),
                  "asrs_verdict":a["verdict"],"combined_verdict":b["verdict"]}
            pairs.append(pair)
            print(json.dumps({"twelfth_disagreement_pair":pair},sort_keys=True))
    out.write_text(json.dumps({"rows":rows,"pairs":pairs,"snapshot_tool_calls":calls,
        "new_model_requests":0,"historical_scores_changed":False,"semantic_correctness_established":False},indent=2,sort_keys=True))

if __name__=="__main__":
    p=argparse.ArgumentParser(description=__doc__)
    for k in ("frozen","current","runs","structural","out"):
        p.add_argument("--"+k,type=Path,required=True)
    a=p.parse_args()
    main(a.frozen.resolve(),a.current.resolve(),a.runs.resolve(),a.structural.resolve(),a.out.resolve())
