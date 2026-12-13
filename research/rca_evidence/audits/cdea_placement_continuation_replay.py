"""Replay unchanged archived model replies through the real new treatment entrypoint.

Inputs were decrypted and validated in a different frozen-source process.
No labels or provider traffic. Fixed replies cannot demonstrate JRA gains.
"""
import argparse
from hashlib import sha256
import json
from pathlib import Path
import sys
from types import SimpleNamespace as NS

from cdea_placement_contrast import SECTION
from cdea_process_metrics import online_windows
from native_main_experiment import ROOT
from native_treatment import execute
from paired_cdea_forensic import privacy_guard, read


def sig(row):
    return row["step"],row["tool"],row["args"],row["status"],row["observation_sha256"]


def native_sig(row):
    return row["step_id"],row["action_type"],row["action_name"],row["action_input"]


def section(p):
    assert SECTION in p
    return json.JSONDecoder().raw_decode(p.rsplit(SECTION,1)[1])[0]


def restore_verified_arm(base, case):
    old=base/"runs"/case/"native_cdea"
    journal=[json.loads(line) for line in (old/"model.jsonl").read_text().splitlines()]
    assert all(sha256(row["prompt"].encode()).hexdigest()==row["prompt_sha256"] for row in journal)
    assert all(row["status"]=="received" for row in journal)
    return old,journal


def replay(base):
    plan=read(base/"runs/plan.json")
    manifest=read(base/"runs/archive-manifest.json")
    assert len(manifest["sha256"])==44 and manifest["complete_arms"]==6
    cases=[]
    for assignment in plan["assignments"]:
        case=assignment["case"]
        original,responses=restore_verified_arm(base,case)
        old=read(original/"result.json")
        trace=read(original/"trace.json")
        old_ledger=read(original/"ledger.json")
        new_prompts=[]
        def recorded(**params):
            r=responses[len(new_prompts)]
            new_prompts.append(params["messages"][0]["content"])
            assert params["model"]==plan["model"] and params["temperature"]==plan["temperature"]
            assert params["max_tokens"]==plan["settings"]["diagnostic_tokens"]
            return NS(id=r["response_id"],model=r["model"],
                choices=[NS(finish_reason=r["finish_reason"],message=NS(content=r["text"]))],
                usage=NS(model_dump=lambda **kw:r["usage"]))
        sdk=NS(chat=NS(completions=NS(create=recorded)))
        dst=base/"replayed"/case/"native_cdea"
        result=execute(ROOT,case,dst,cdea=True,asrs=False,settings=plan["settings"],
              model=plan["model"],temperature=plan["temperature"],qwen=plan["qwen"],sdk=sdk,
              shared_output_protocol=plan["shared_output_protocol"],stateful_cdea=True)
        out=read(dst/"ledger.json")
        decisions=read(dst/"advice.json")
        fresh=[r for r in decisions if r.get("trigger")=="scoped_placement_prerequisite_continuation"]
        assert len(new_prompts)==len(responses)==result["model_calls"]==old["model_calls"]
        assert result["status"]==old["status"] and result["predictions"]==old["predictions"]
        assert [native_sig(s) for s in read(dst/"trace.json")["steps"]]==[native_sig(s) for s in trace["steps"]]
        assert not read(dst/"reviews.json")
        original_rows=[sig(s) for s in old_ledger]
        row=dict(case=case,archived_model_replies=len(responses),same_fixed_reply_predictions=True,
                 same_native_actions=True,official_scores_rerun=False)
        if case.endswith("/scheduling/66"):
            # The four original tool receipts and internal symptom choice are
            # unchanged. One real snapshot read is added before fixed Submit.
            assert len(fresh)==1 and len(out)==len(old_ledger)+1
            assert [sig(e) for e in out[:-1]]==original_rows
            assert trace["steps"][-2]["action_type"]=="internal"
            assert trace["steps"][-2]["action_name"]=="SelectSymptom"
            assert fresh[0]["continuation_after_step"]==trace["steps"][-2]["step_id"]==4
            r=fresh[0]["read"]["receipt"]
            assert r==out[-1] and r["tool"]=="DescribeResource" and r["status"]=="observed" and not r["error"]
            assert r["step"]<0 and r["args"]["name"]==old["predictions"][0]["fault_object"].split("/")[1]
            assert all(sig(r)!=sig(e) for e in old_ledger)
            assert r["observation_sha256"]==sha256(next(o["observation"] for o in read(dst/"observations.json")
                                                       if o["step"]==r["step"]).encode()).hexdigest()
            before=section(new_prompts[3])
            after=section(new_prompts[4])
            assert before["scoped_pending_input"]["tool"]=="DescribeResource"
            assert before["scoped_pending_input"]["arguments"]==r["args"]
            assert after["scoped_pending_input"] is None
            contrast,=after["comparisons"]
            assert contrast["captured_nodes"]==4
            assert contrast["non_cordoned_nodes"]==3
            assert contrast["matches_active_template_and_cordoned"]==1
            assert contrast["joint_cover_without_singleton"]
            incident=contrast["incident_trigger_comparison"]
            assert incident["snapshot_fit"]=="only_joint_predicates_cover_snapshot"
            assert incident["trigger_comparison"]=="unresolved_between_displayed_mechanisms"
            assert incident["candidates_ranked_by_incident_evidence"]==[]
            assert contrast["not_blocked_by_displayed_predicates"]==0
            assert contrast["conditions"]["cordon"]["blocked_nodes"]==1
            assert contrast["conditions"]["effective_pod_selector"]["blocked_nodes"]==0
            assert contrast["conditions"]["active_template_required_affinity"]["blocked_nodes"]==3
            assert r["step"] in contrast["conditions"]["active_template_required_affinity"]["refs"]
            assert not contrast["same_attempt_linkage_verified"] and not contrast["global_exclusion_verified"]
            # The native renderer must deliver a live, receipt-bound M
            # transition alongside the earlier competing local witness.
            from cdea_online_state import MARKER
            update = json.JSONDecoder().raw_decode(new_prompts[4].rsplit(MARKER, 1)[1])[0]
            packet = update["candidate_reconsideration"]
            assert "relative_comparison_advice" not in packet
            affinity = "node_affinity_mismatch@" + contrast["target"]
            cordon = "node_cordon_mismatch@" + contrast["target"]
            change, = [c for c in packet["changes"] if c["candidate"] == affinity and c["axis"] == "M"]
            assert change["ref"] == r["step"] and change["before"] == "unknown" and change["after"] == "supported"
            assert any(p["candidate"] == cordon and p["verdict"] == "supported" for p in change["peers"])
            relation = contrast["displayed_relations"]
            assert sorted([affinity, cordon]) in relation["joint_covers"]
            assert packet["initiating_change"] == packet["upstream_downstream"] == "unknown"
            assert packet["mutual_exclusion"] == relation["same_attempt"] == "unknown"
            actions = {a["ref"]: a for a in result["online_evidence"]["state"]["A"]}
            assert "support" in actions[r["step"]]["contribution"]["kinds"]
            assert r["step"] in actions[fresh[0]["prerequisite_receipt"]]["contribution"]["dependent_refs"]
            row.update(receipt_bound_reconsideration_delivered=True, observed_joint_cover=True,
                       temporal_trigger="unknown", prerequisite_use_verified=True)
            all_verdicts=result["online_evidence"]["state"]["V"]
            for k in ("node_cordon_mismatch","node_affinity_mismatch"):
                assert all_verdicts[k+"@"+contrast["target"]]==dict(B="supported",M="supported",L="unknown",X="unknown")
            spans=result["online_evidence"]["semantic_shadow"]["frames"][4]
            assert r["step"] in spans["visible_refs"]
            row.update(original_receipts_identical_before_new_read=True,obligation_visible_before_internal=True,
                continuation_after_step=4,added_tool="DescribeResource",added_scoped_resource="Deployment",
                added_observation_sha256=r["observation_sha256"],read_is_actual_snapshot_return=True,
                delivered_new_receipt_in_final_request=True,
                captured_nodes=4,cordon_blocks=1,template_blocks=3,selector_blocks=0,remaining_unblocked=0,
                affinity_cordon_coexistence=True,same_attempt_linkage_verified=False,global_exclusion_verified=False,
                incident_trigger_comparison=incident["trigger_comparison"],snapshot_fit=incident["snapshot_fit"])
        else:
            assert not fresh and [sig(s) for s in out]==original_rows
            row.update(same_acquisition_receipts=True,extra_continuations=0)
        row["process_metrics"] = online_windows(result["online_evidence"])
        cases.append(row)
    summary=dict(archived_files_verified=44,cases=cases,provider_calls=0,labels_read=0,
                 scope="frozen_response_replay_not_new_diagnosis_or_jra")
    (base/"placement-continuation-verified.json").write_text(json.dumps(summary,sort_keys=True))
    print("AUDIT_PUBLIC "+json.dumps(summary),flush=True)


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("base",type=Path)
    args=p.parse_args()
    privacy_guard(blind=True)
    replay(args.base)


if __name__=="__main__":
    try:
        main()
    except Exception as exc:
        import traceback
        where=[(Path(frame.filename).name,frame.name,frame.lineno) for frame in traceback.extract_tb(exc.__traceback__)]
        print("AUDIT_ERROR "+json.dumps(dict(kind=type(exc).__name__,where=where)),file=sys.stderr,flush=True)
        sys.exit(1)
