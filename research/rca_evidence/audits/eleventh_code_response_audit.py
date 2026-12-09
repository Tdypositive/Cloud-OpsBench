"""Classify archived v2 code-comparison contract failures, not semantic truth."""
import argparse
from collections import Counter
from hashlib import sha256
import json
from pathlib import Path
import sys

def read(p):
    return json.loads(p.read_text(encoding="utf-8"))

def classify(packet,response):
    from code_semantic_review import CAUSES,compatible_effect,validate_response,digest
    flags=set()
    if not isinstance(response,dict):
        return ["not_json_object"]
    keys={"packet_id","verdict","selected_cause","files","effect_id","effect_quote","rationale"}
    if set(response)!=keys:
        return ["response_key_set_mismatch"]
    if packet["packet_id"]!=digest({k:v for k,v in packet.items() if k!="packet_id"}) or response["packet_id"]!=packet["packet_id"]:
        flags.add("packet_identity_mismatch")
    verdict=response["verdict"]
    if verdict not in ("code_more_supported","other_more_supported","undetermined"):
        flags.add("invalid_verdict")
    if not isinstance(response["rationale"],str) or not 1<=len(response["rationale"].strip())<=600:
        flags.add("rationale_length_or_type")
    if not isinstance(response["files"],list):
        return sorted(flags|{"files_not_list"})
    source={s["ref"]:s for s in packet["sources"]}
    seen=set()
    positive=[]
    unknown=0
    for row in response["files"]:
        if not isinstance(row,dict) or set(row)!={"ref","status","cause","line_start","line_end","reason"}:
            flags.add("file_key_set_mismatch")
            continue
        ref=row["ref"]
        if type(ref) is not int or ref not in source or ref in seen:
            flags.add("foreign_duplicate_or_nonnumeric_file_ref")
            continue
        seen.add(ref)
        if not isinstance(row["reason"],str) or not 1<=len(row["reason"].strip())<=200:
            flags.add("file_reason_length_or_type")
        if row["status"]=="mechanism_indicated":
            cause,start,end=(row[k] for k in ("cause","line_start","line_end"))
            if not isinstance(cause,str) or cause not in CAUSES:
                flags.add("unknown_code_cause")
            positive.append(cause)
            lines=source[ref]["lines"]
            if not (type(start) is int and type(end) is int and 1<=start<=end<=len(lines)):
                flags.add("source_line_bounds")
            else:
                span=lines[start-1:end]
                if any(type(line[0]) is not int or line[0]!=i or not isinstance(line[1],str) for i,line in enumerate(span,start)):
                    flags.add("invalid_source_line_identity")
                elif not "\n".join(line[1] for line in span).strip():
                    flags.add("empty_source_span")
        elif row["status"] in ("no_specific_mechanism","unknown"):
            if any(row[k] is not None for k in ("cause","line_start","line_end")):
                flags.add("nonpositive_file_nonnull_fields")
            unknown+=row["status"]=="unknown"
        else:
            flags.add("invalid_file_status")
    if seen!=set(source):
        flags.add("incomplete_file_coverage")
    cause=response["selected_cause"]
    if verdict=="code_more_supported":
        if not isinstance(cause,str) or cause not in CAUSES or not positive:
            flags.add("unsupported_selected_cause")
        if any(c!=cause for c in positive):
            flags.add("multiple_or_inconsistent_positive_causes")
        if unknown:
            flags.add("unknown_files_in_positive_verdict")
        effects={e["id"]:e for e in packet["effects"]}
        idx=response["effect_id"]
        quote=response["effect_quote"]
        if type(idx) is not int or idx not in effects:
            flags.add("invalid_effect_id")
        elif not isinstance(cause,str) or not compatible_effect(effects[idx],cause):
            flags.add("ineligible_or_incompatible_effect")
        elif not isinstance(quote,str) or not quote.strip() or quote not in effects[idx]["text"]:
            flags.add("effect_exact_quote_mismatch")
    elif any(response[k] is not None for k in ("selected_cause","effect_id","effect_quote")):
        flags.add("nonpositive_verdict_nonnull_fields")
    if packet["schema"]=="code_source_hypothesis_v1" and (verdict!="undetermined" or any(e.get("effect_eligible") for e in packet["effects"])):
        flags.add("invalid_source_only_verdict")
    if (validate_response(packet,response) is None)!=bool(flags):
        raise ValueError("Audit classifier differs from frozen validator")
    return sorted(flags)

def main(frozen,runs,structural,out):
    sys.path.insert(0,str(frozen/"research/rca_evidence/runtime"))
    from code_semantic_review import review_prompt
    rows=[]
    for run in read(structural)["rows"]:
        path=runs/run["case"]/run["arm"]
        for line in (path/"model.jsonl").read_text().splitlines():
            req=json.loads(line)
            if req.get("request_kind")!="performance_semantic_shadow":
                continue
            packet=json.loads(req["prompt"].rsplit("\n",1)[1])
            if packet.get("schema") not in {"code_comparison_v2","code_source_hypothesis_v1"}:
                continue
            assert req["prompt"]==review_prompt(packet) and req["packet_id"]==packet["packet_id"]
            assert sha256(req["prompt"].encode()).hexdigest()==req["prompt_sha256"]
            try:
                response=json.loads(req["text"])
            except (ValueError,TypeError):
                response=None
            defects=classify(packet,response)
            row={"case":run["case"],"arm":run["arm"],"request_round":req["round"],
                 "schema":packet["schema"],"source_count":len(packet["sources"]),
                 "effect_count":len(packet["effects"]),"valid":not defects,
                 "defects":defects,"terminal_draft_correct":run["terminal"].get("draft_correct"),
                 "finish_reason":req.get("finish_reason") if req.get("finish_reason") in {"stop","length"} else "other"}
            rows.append(row)
            print(json.dumps({"eleventh_code_response":row},sort_keys=True))
    summary={"code_reviews":len(rows),"invalid_reviews":sum(not r["valid"] for r in rows),
             "defects":dict(Counter(f for r in rows for f in r["defects"])),
             "new_model_requests":0,"semantic_correctness_established":False}
    print(json.dumps({"eleventh_code_response_summary":summary},sort_keys=True))
    out.write_text(json.dumps({"summary":summary,"rows":rows},indent=2,sort_keys=True))

if __name__=="__main__":
    p=argparse.ArgumentParser(description=__doc__)
    for k in ("frozen","runs","structural","out"):
        p.add_argument("--"+k,type=Path,required=True)
    a=p.parse_args()
    main(a.frozen.resolve(),a.runs.resolve(),a.structural.resolve(),a.out.resolve())
