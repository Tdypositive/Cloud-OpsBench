"""Offline structural failure audit. Never call a model or emit response text."""
import json
from collections import Counter
from pathlib import Path

from performance_semantic_review import ASSESSMENTS, VERDICTS, validate_response
from semantic_comparison_ablation import ARMS, verify_design
from semantic_comparison_run import verified_attempt_rows
from semantic_comparison_cohort import load


def diagnose(packet, row):
    if row.get("status")!="received":
        return ["provider_failure"]
    if row.get("finish_reason")!="stop":
        return ["incomplete_response"]
    try:
        obj=json.loads(row.get("text"))
    except (TypeError,json.JSONDecodeError):
        return ["malformed_json"]
    if validate_response(packet,obj):
        return ["valid"]
    if not isinstance(obj,dict):
        return ["not_object"]
    issues=set()
    if set(obj)!={"packet_id","verdict","signal_ref","files","rationale"}:
        issues.add("top_level_keys")
    if obj.get("packet_id")!=packet["packet_id"]:
        issues.add("packet_identity")
    verdict=obj.get("verdict")
    if not isinstance(verdict,str) or verdict not in VERDICTS:
        issues.add("verdict_enum")
    ref=obj.get("signal_ref")
    if type(ref) is not int or ref!=packet["signal"]["ref"]:
        issues.add("signal_reference")
    rationale=obj.get("rationale")
    if not isinstance(rationale,str) or not 1<=len(rationale.strip())<=300:
        issues.add("rationale_length_or_type")
    rows=obj.get("files")
    if not isinstance(rows,list):
        return sorted(issues|{"files_not_list"})
    expected={s["ref"]:s for s in packet["sources"]}
    seen=set()
    indications=unknown=0
    for item in rows:
        if not isinstance(item,dict):
            issues.add("file_not_object")
            continue
        if set(item)!={"ref","status","line_start","line_end","quote","reason"}:
            issues.add("file_keys")
        ref=item.get("ref")
        if type(ref) is not int or ref not in expected or ref in seen:
            issues.add("file_reference")
            continue
        seen.add(ref)
        status=item.get("status")
        reason=item.get("reason")
        if not isinstance(reason,str) or not 1<=len(reason.strip())<=160:
            issues.add("file_reason_length_or_type")
        if not isinstance(status,str) or status not in ASSESSMENTS:
            issues.add("file_status_enum")
            continue
        start,end,quote=item.get("line_start"),item.get("line_end"),item.get("quote")
        if status=="code_mechanism_indicated":
            indications+=1
            lines=expected[ref]["text"].splitlines()
            if type(start) is not int or type(end) is not int or not 1<=start<=end<=len(lines):
                issues.add("line_range")
            elif not isinstance(quote,str) or not quote.strip():
                issues.add("quote_missing_or_type")
            elif quote!="\n".join(lines[start-1:end]):
                issues.add("quote_exact_mismatch")
                normalized=lambda text:" ".join(text.split())
                if normalized(quote)==normalized("\n".join(lines[start-1:end])):
                    issues.add("quote_whitespace_only")
                else:
                    # Check exact excerpt anywhere in the same file without
                    # revealing source or assuming the excerpt proves causation.
                    matches=sum(quote=="\n".join(lines[i:i+len(quote.splitlines())])
                                for i in range(len(lines)))
                    if matches==1:
                        issues.add("quote_unique_elsewhere")
                    elif matches>1:
                        issues.add("quote_ambiguous_elsewhere")
                    else:
                        issues.add("quote_not_exact_in_file")
        else:
            unknown+=status=="unknown"
            if any(v is not None for v in (start,end,quote)):
                issues.add("non_indication_has_location")
    if seen!=set(expected):
        issues.add("incomplete_file_coverage")
    if (verdict=="resource_pressure_more_supported" and (indications or unknown)
            or verdict=="code_mechanism_indicated" and not indications):
        issues.add("verdict_file_inconsistency")
    return sorted(issues or {"unexplained_validator_rejection"})


def audit(root):
    verify_design(root/"cohort",root/"views")
    results={}
    for arm in ARMS:
        view=root/"views"/arm
        run=root/"runs"/arm
        rows=verified_attempt_rows(view,run)
        issues=Counter()
        combinations=Counter()
        raw_verdicts=Counter()
        status_counts=Counter()
        journal=[json.loads(line) for line in (run/"model.jsonl").read_text().splitlines() if line.strip()]
        for item,status in rows:
            status_counts[status]+=1
            attempt=load(run/"attempts"/(item["item_id"]+".json"))
            packet=load(view/"packets"/(item["item_id"]+".json"))
            record=journal[attempt["request_round"]-1]
            reasons=diagnose(packet,record)
            if (reasons==["valid"]) != (status in VERDICTS):
                raise ValueError("Failure audit disagrees with frozen validator")
            issues.update(reasons)
            combinations[tuple(reasons)]+=1
            try:
                value=json.loads(record.get("text"))
                verdict=value.get("verdict") if isinstance(value,dict) else None
            except (TypeError,json.JSONDecodeError):
                verdict=None
            raw_verdicts[verdict if isinstance(verdict,str) and verdict in VERDICTS else "unknown_or_invalid_enum"]+=1
        results[arm]={"statuses":dict(status_counts),"issue_counts":dict(issues),
                      "issue_combinations":[{"issues":list(k),"count":v} for k,v in sorted(combinations.items())],
                      "unvalidated_verdict_counts":dict(raw_verdicts)}
    return {"scope":"post_run_structure_audit_not_acceptance","arms":results,"new_model_calls":0}


if __name__=="__main__":
    import argparse
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("root",type=Path)
    args=parser.parse_args()
    print(json.dumps(audit(args.root),sort_keys=True))
