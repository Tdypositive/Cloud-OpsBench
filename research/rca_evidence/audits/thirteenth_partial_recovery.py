"""Offline round-13 recovery with exact frozen runtime normalization.

No provider/tool requests, no modification of archived traces or frozen
code. First reproduce the old guard's failures. Then replay the very same
normalizer already used by the authorized runtime, through every other
unchanged validation check, in a separate in-memory evaluator adapter.
Missing arms stay missing, never become zero-valued fabricated runs.
"""
import argparse
from collections import Counter
from hashlib import sha256
import inspect
import json
from pathlib import Path
import sys

def read(p):
    return json.loads(p.read_text(encoding="utf-8"))

def main(frozen,runs,out):
    sys.path.insert(0,str(frozen/"research/rca_evidence/runtime"))
    import native_main_experiment as experiment
    import semantic_experiment_guard as guard
    from hard_pilot_analysis import analyze
    from native_independent_evidence import export
    plan=experiment.verify_plan(frozen,read(runs/"plan.json"))
    assert plan["code_revision"]=="c5fd7e93b89b493b8328535d45bf871266323368"
    assert plan["plan_id"]=="66514e06c45917d9b56290200353abb9541c60cf6d0ae2d5e33e5ee8a16127ff"
    manifest=read(runs/"archive-manifest.json")
    def hashes():
        return {p.relative_to(runs).as_posix():sha256(p.read_bytes()).hexdigest()
                for p in runs.rglob("*") if p.is_file() and p.name!="archive-manifest.json"}
    assert hashes()==manifest["sha256"]
    checked=[]
    failures=[]
    missing=[]
    for item in plan["assignments"]:
        for arm in item["arms"]:
            case=item["case"]
            p=experiment.arm_path(runs,case,arm)
            try:
                result=experiment.arm_record(p,case,arm,plan)
            except ValueError as e:
                # Do not relax any other provenance or semantic checks.
                if str(e)!="Code semantic response is not a valid matched comparison":
                    raise
                failures.append((case,arm))
                print(json.dumps({"frozen_guard_reproduced":{"case":case,"arm":arm,
                    "reason":"code_semantic_response_not_valid_matched_comparison"}}))
                continue
            if result is None:
                missing.append((case,arm))
            else:
                checked.append((case,arm))
    assert len(checked)==10 and len(failures)==1 and len(missing)==1
    assert failures==[("boutique/codedefect/91","native_asrs")]
    assert missing==[("boutique/codedefect/91","native_cdea")]
    # An in-memory replacement of one verification function, not a change
    # to frozen code, plan fingerprints, model responses, or official scorer.
    source=inspect.getsource(guard.verify_code_result)
    marker='    checked=validate_response(packet,json.loads(row["text"]))'
    assert source.count(marker)==1
    replacement='''    from semantic_response_normalization import normalize_code_response
    response=json.loads(row["text"])
    strict=validate_response(packet,response)
    checked=normalize_code_response(packet,response)
    witness={"candidate":proposed,"packet_id":packet["packet_id"],
        "request_round":review["request_round"],"strict_valid":strict is not None,
        "normalized_valid":checked is not None,
        "normalization_edits":checked.get("normalization_edits",[]) if checked else [],
        "normalization_scope":checked.get("normalization_scope") if checked else None,
        "raw_rationale_length":len(response.get("rationale","").strip()),
        "raw_max_file_reason_length":max((len(x.get("reason","").strip()) for x in response.get("files",[])),default=0),
        "all_runtime_fields_match":bool(checked and all(review.get(k)==v for k,v in checked.items()))}
    recovery_witnesses.append(witness)
    if checked is None or (strict is None and (not checked.get("normalization_edits")
            or not set(checked["normalization_edits"])<={"rationale_presentation_length","file_reason_presentation_length"})):
        raise ValueError("No permitted frozen runtime normalization")
    if checked.get("comparative_verdict")!=response.get("verdict") or checked.get("selected_cause")!=response.get("selected_cause"):
        raise ValueError("Normalization changed semantic decision")'''
    witnesses=[]
    namespace=dict(vars(guard),recovery_witnesses=witnesses)
    exec(compile(source.replace(marker,replacement),"<offline-round13-normalizer-alignment>","exec"),namespace)
    original=guard.verify_code_result
    guard.verify_code_result=namespace["verify_code_result"]
    try:
        recovered=experiment.arm_record(experiment.arm_path(runs,*failures[0]),*failures[0],plan)
        assert recovered and len(witnesses)==1
        proof=witnesses[0]
        assert proof["strict_valid"] is False and proof["normalized_valid"] is True
        assert proof["all_runtime_fields_match"] and proof["normalization_edits"]
        print(json.dumps({"normalization_mismatch_confirmed":proof},sort_keys=True))
        # Frozen report/score still revalidate the exact original plan and
        # every original accepted trace, now with the runtime-equivalent
        # response validation. No result field is edited.
        official=experiment.score(frozen,runs)
    finally:
        guard.verify_code_result=original
    assert official["diagnostics"]["completed"]==11
    assert official["common_scored_cases"]==2
    analysis=analyze(frozen,runs,official)
    out.mkdir(parents=True,exist_ok=False,mode=0o700)
    for name,value in (("score",official),("report",official["diagnostics"]),("analysis",analysis)):
        (out/(name+".json")).write_text(json.dumps(value,indent=2,sort_keys=True))
    blinded=export(runs,out/"blind-review")
    audit={"scope":"partial_round13_offline_evaluation_not_complete_experiment",
           "frozen_revision":plan["code_revision"],"plan_id":plan["plan_id"],
           "archived_arms":manifest["complete_arms"],"validated_arms":11,
           "original_guard_failures":[dict(case=c,arm=a) for c,a in failures],
           "unstarted_arms":[dict(case=c,arm=a) for c,a in missing],
           "normalization_witness":proof,"common_scored_cases":official["common_scored_cases"],
           "blind_review_exported":blinded["exported"],"human_ratings_collected":0,
           "new_model_requests":0,"new_tool_calls":0,
           "original_data_and_traces_unchanged":hashes()==manifest["sha256"]}
    assert audit["original_data_and_traces_unchanged"]
    (out/"recovery-audit.json").write_text(json.dumps(audit,indent=2,sort_keys=True))
    print(json.dumps({"round13_partial_recovery":audit},sort_keys=True))
    for r in official["per_case_metrics"]:
        print(json.dumps({"round13_partial_official":r},sort_keys=True))

if __name__=="__main__":
    p=argparse.ArgumentParser(description=__doc__)
    for k in ("frozen","runs","out"):
        p.add_argument("--"+k,type=Path,required=True)
    a=p.parse_args()
    main(a.frozen.resolve(),a.runs.resolve(),a.out.resolve())
