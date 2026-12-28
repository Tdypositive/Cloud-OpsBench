"""Replay actual terminal qualification and audit delivered evidence for CDEA.

Historical candidates are evaluated only after the run. No labels are read
by the evaluators, no new provider requests or tool reads are made, and no
archived decision is changed. Qualification is not final acceptance.
"""
import argparse
import importlib.util
import json
from pathlib import Path
import sys
from types import SimpleNamespace

def read(path):
    return json.loads(path.read_text(encoding="utf-8"))

def main(frozen,current,runs,structural,out):
    sys.path.insert(0,str(frozen/"research/rca_evidence/runtime"))
    from evidence_ledger import EvidenceLedger
    from asrs_code_defect import CAUSES,code_conditions
    from code_semantic_review import prepare_packet,effect_context
    from asrs_semantic_stop import assess_semantic_stop
    from performance_code_scope import ledger_source_scope
    from asrs_draft_score import terminal_draft
    spec=importlib.util.spec_from_file_location("current_response_normalization",
        current/"research/rca_evidence/runtime/review/semantic_response_normalization.py")
    normalization=importlib.util.module_from_spec(spec)
    spec.loader.exec_module(normalization)
    spec=importlib.util.spec_from_file_location("current_native_semantic_acquisition",
        current/"research/rca_evidence/runtime/integration/native_semantic_acquisition.py")
    acquisition=importlib.util.module_from_spec(spec)
    spec.loader.exec_module(acquisition)
    outcomes=[]
    deliveries=[]
    for row in read(structural)["rows"]:
        case,arm=row["case"],row["arm"]
        if arm=="native_baseline":
            continue
        path=runs/case/arm
        trace=read(path/"trace.json")
        result=read(path/"result.json")
        events=read(path/"reviews.json")
        entries=read(path/"ledger.json")
        observations=read(path/"observations.json")
        ledger=EvidenceLedger(trace["metadata"]["namespace"])
        for r in observations:
            ledger.append(SimpleNamespace(step_id=r["step"],action_name=r["tool"],
                action_input=r["arguments"],observation=r["observation"],error=r["error"]))
        assert ledger.entries==entries
        if arm in {"native_asrs","native_cdea_asrs"} and row["status"]!="accept":
            draft,why=terminal_draft(result,events)
            if not draft or draft["root_cause"] not in CAUSES:
                continue
            event=events[-1]
            shadow=event.get("performance_semantic_shadow") or {}
            journal=[json.loads(l) for l in (path/"model.jsonl").read_text().splitlines() if l.strip()]
            reqs=[r for r in journal if r.get("request_kind")=="performance_semantic_shadow"
                  and r["round"]==shadow.get("request_round")]
            if len(reqs)!=1:
                raise ValueError("Missing exact historical terminal semantic request")
            req=reqs[0]
            candidate,info=code_conditions(ledger,draft,observable=True)
            packet=prepare_packet(ledger,candidate,info)["packet"]
            archived=json.loads(req["prompt"].rsplit("\n",1)[1])
            assert packet==archived and req["packet_id"]==packet["packet_id"]
            review=normalization.normalize_code_response(packet,json.loads(req["text"]))
            assert len(journal)==result["model_calls"]
            # Freeze original gate, plan and evidence; only project response length.
            # The terminal semantic request was the last charged request for
            # these abstentions, so the remaining budget is exactly known.
            assert req["round"]==len(journal)
            gate=event["asrs_decision"]
            plan=event["runtime_plan"]
            checked=assess_semantic_stop(ledger,candidate,info,gate,plan,review,
                draft_fresh=not event["strict_followups"],
                remaining_models=result["settings"]["models"]-len(journal))
            item={"case":case,"arm":arm,"historical_status":row["status"],
                  "historical_draft_correct":row["terminal"]["draft_correct"],
                  "same_packet_verified":True,"normalized_valid":review is not None,
                  "normalized_verdict":review.get("comparative_verdict") if review else None,
                  "normalized_selected_cause":review.get("selected_cause") if review else None,
                  "normalized_effect_ref":review.get("effect_ref") if review else None,
                  "normalized_effect_id":review.get("effect_id") if review else None,
                  "eligibility":checked["decision"],"required_next_action":checked["required_next_action"],
                  "reasons":checked["reasons"],"final_acceptance_established":False,
                  "new_model_requests":0}
            outcomes.append(item)
            print(json.dumps({"eleventh_qualification_replay":item},sort_keys=True))
        if arm!="native_cdea" or row["status"]!="accept":
            continue
        # Examine only what was actually present in the final Submit request.
        submitted=[s for s in trace["steps"] if s.get("action_type")=="submit"]
        assert len(submitted)==1
        prompt=submitted[0]["prompt"]
        marker="## Recorded CDEA automatic observations\n"
        auto=json.loads(prompt.rsplit(marker,1)[1]) if marker in prompt else []
        visible_auto={r["ref"]:r for r in auto}
        preds=result["predictions"]
        index=acquisition.evidence_index(ledger)
        print(json.dumps({"eleventh_cdea_index_replay":{"case":case,"arm":arm,
            "index":index,"scope":"fixed_archived_observations_not_new_diagnosis"}},sort_keys=True))
        for p in preds:
            if p["root_cause"] not in CAUSES or not p["fault_object"].startswith("app/"):
                continue
            app=p["fault_object"][4:]
            scope=ledger_source_scope(ledger,app)
            c,i=code_conditions(ledger,p,observable=True)
            packet=prepare_packet(ledger,c,i)
            effect=effect_context(ledger,app)
            refs=set(scope["source_refs"])|set(scope["listing_refs"])|{e["ref"] for e in effect["effects"]}
            visible=set()
            for ref in refs:
                raw=ledger.raw(ref)
                if ref<0:
                    if ref in visible_auto and visible_auto[ref]["observation"]==raw:
                        visible.add(ref)
                elif isinstance(raw,str) and raw and raw in prompt:
                    visible.add(ref)
            item={"case":case,"arm":arm,"rank":p["rank"],"candidate_cause":p["root_cause"],
                  "official_top1_JRA":row["metrics"]["JRA"],"binding":c.conditions["B"],
                  "source_status":scope["status"],"listed_count":scope["listed_count"],
                  "observed_count":scope["observed_count"],"effect_status":effect["status"],
                  "eligible_effect_count":sum(e["effect_eligible"] for e in effect["effects"]),
                  "compatible_effect_count":sum(e["effect_eligible"] and
                      ("compatible_code_causes" not in e or p["root_cause"] in e["compatible_code_causes"])
                      for e in effect["effects"]),
                  "packet_status":packet["status"],"required_receipts":len(refs),
                  "visible_receipts":len(visible),
                  "scope":"actual_receipt_delivery_not_semantic_correctness"}
            deliveries.append(item)
            print(json.dumps({"eleventh_cdea_delivery":item},sort_keys=True))
    summary={"held_candidates":len(outcomes),"eligible_for_next_review":sum(
        r["eligibility"]=="eligible_for_experimental_review" for r in outcomes),
        "delivery_rows":len(deliveries),"new_model_requests":0,"new_tool_calls":0,
        "historical_score_changed":False,"final_acceptance_established":False}
    print(json.dumps({"eleventh_qualification_delivery_summary":summary},sort_keys=True))
    out.write_text(json.dumps({"summary":summary,"qualification":outcomes,"delivery":deliveries},
        sort_keys=True,indent=2),encoding="utf-8")

if __name__=="__main__":
    p=argparse.ArgumentParser(description=__doc__)
    for key in ("frozen","current","runs","structural","out"):
        p.add_argument("--"+key,type=Path,required=True)
    a=p.parse_args()
    main(a.frozen.resolve(),a.current.resolve(),a.runs.resolve(),a.structural.resolve(),a.out.resolve())
