"""Read historical code comparison packets without resampling the model.

Only typed evidence counts, fixed-schema verdicts and citation-validation
outcomes are exported. No raw prompts, source text, rationale or labels.
"""
import argparse
from collections import Counter
from hashlib import sha256
import json
from pathlib import Path
import sys

def read(p):
    return json.loads(p.read_text(encoding="utf-8"))

def main(root,runs,out,round_no):
    sys.path.insert(0,str(root/"research/rca_evidence/runtime"))
    from semantic_response_normalization import normalize_code_response
    from code_semantic_review import compatible_effect
    from performance_semantic_review import digest
    from asrs_decision import Candidate,Finding
    from code_semantic_review import packet_qualification
    from asrs_obstacles import comparison_content
    from observation_helpers import decode_log
    from asrs_performance import KINDS
    from asrs_code_defect import CAUSES
    plan=read(runs/"plan.json")
    rows=[]
    for assignment in plan["assignments"]:
        case=assignment["case"]
        for arm in assignment["arms"]:
            if arm not in ("native_asrs","native_cdea_asrs"):
                continue
            path=runs/case/arm
            events=read(path/"reviews.json")
            journal=[json.loads(l) for l in (path/"model.jsonl").read_text().splitlines() if l.strip()]
            observations=read(path/"observations.json")
            # Inventory actual read evidence at each submission, not
            # observations appearing only in later attempts.
            for r in journal:
                if r.get("request_kind")!="performance_semantic_shadow":
                    continue
                assert sha256(r["prompt"].encode()).hexdigest()==r["prompt_sha256"]
                packet=json.loads(r["prompt"].rsplit("\n",1)[1])
                if packet.get("schema") not in ("code_comparison_v2","code_source_hypothesis_v1"):
                    continue
                assert packet["packet_id"]==r["packet_id"]==digest({k:v for k,v in packet.items() if k!="packet_id"})
                if r.get("status")!="received" or r.get("finish_reason")!="stop":
                    raise ValueError("Expected received complete historical semantic reply")
                response=json.loads(r["text"])
                checked=normalize_code_response(packet,response)
                # Match the exact recorded request, including reused packet
                # events. A cached assessment need not be a new call.
                matched=[e for e in events if e.get("performance_semantic_shadow",{}).get("request_round")==r["round"]]
                assert matched
                for event in matched:
                    review=event["performance_semantic_shadow"]
                    assert review["packet_id"]==packet["packet_id"]
                    assert checked is not None
                    assert all(review.get(k)==v for k,v in checked.items())
                    lead=event["lead_candidate"]
                    cause=lead["root_cause"]
                    assert cause in CAUSES
                    candidate=Candidate(cause+"@"+lead["fault_object"],"snapshot",Finding(),Finding(),Finding(),Finding())
                    qual=packet_qualification(packet,checked,candidate)
                    effects=packet.get("effects",[])
                    kinds=Counter()
                    for e in effects:
                        if e["source"]=="GetAlerts":
                            # Expose only a known fixed vocabulary, not
                            # arbitrary captured alert text.
                            head=e["text"].partition(" | ")[0]
                            kind=KINDS.get(head)
                            if kind is None:
                                kind=("filesystem_write_surge" if head=="FILESYSTEM_WRITE_SURGE [fs_write_bytes]"
                                      else "filesystem_read_surge" if head=="FILESYSTEM_READ_SURGE [fs_read_bytes]"
                                      else "unclassified_alert")
                        else:
                            kind=e.get("effect_kind") or ("scoped_error_log" if e["source"]=="GetErrorLogs" else "scoped_recent_log")
                        kinds[kind+(":eligible" if e.get("effect_eligible") else ":context_only")]+=1
                    # In undetermined/other verdicts the response schema
                    # requires a null effect citation. It is not a malformed
                    # quote. Keep this distinct from an invalid positive claim.
                    record={"round":round_no,"case":case,"arm":arm,"submission_step":event["round"],
                        "request_round":r["round"],"cached_assessment":bool(review.get("reused")),
                        "decision":event["decision"],"candidate_cause":cause,
                        "verdict":checked["comparative_verdict"],"reviewed_sources":checked["reviewed_source_count"],
                        "unknown_sources":checked["unknown_source_count"],
                        "indication_causes":dict(Counter(i["cause"] for i in checked.get("code_indications",[]))),
                        "eligible_effects":sum(e.get("effect_eligible") is True for e in effects),
                        "compatible_effects":sum(compatible_effect(e,cause) for e in effects),
                        "effect_kinds":dict(kinds),
                        "effect_citation_null_by_schema":response["verdict"]!="code_more_supported" and response["effect_id"] is None and response["effect_quote"] is None,
                        "qualification_reasons":qual["reasons"],
                        "material_content_hash":comparison_content(packet),
                        "structural_validation_reproduced":True}
                    rows.append(record)
                    print(json.dumps({"code_comparator_audit":record},sort_keys=True),flush=True)
    assert rows
    out.parent.mkdir(parents=True,exist_ok=True)
    out.write_text(json.dumps({"scope":"historical_structural_review_not_semantic_truth","rows":rows,"new_provider_requests":0},indent=2,sort_keys=True))
    print(json.dumps({"code_comparator_audit_complete":True,"events":len(rows),"new_provider_requests":0}))

if __name__=="__main__":
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--root",type=Path,required=True)
    p.add_argument("--runs",type=Path,required=True)
    p.add_argument("--out",type=Path,required=True)
    p.add_argument("--round",type=int,required=True)
    a=p.parse_args()
    main(a.root.resolve(),a.runs.resolve(),a.out,a.round)
