"""Audit actual automatic reads and model-directed recovery opportunities.

All comparisons use archived receipt prefixes, frozen validators and native
tool schemas. No tool result is requested, no label is read and no model
is called. Terminal drafts are retrospective audit inputs only; do not
pretend their identities were known before the original Submit.
"""
import argparse
from collections import Counter
import json
from pathlib import Path
import sys

from native_stop_recovery import continuation


def read(path):
    return json.loads(path.read_text(encoding="utf-8"))


def findings(evaluated):
    return {c.identity:dict(c.conditions) for c,_ in evaluated}


def readiness(info):
    v=info.get("semantic_review_readiness") or {}
    return v.get("status")


def audit(frozen,runs):
    sys.path.insert(0,str(frozen/"research/rca_evidence/runtime"))
    sys.path.insert(0,str(frozen/"agents/cloudops_skill_agent"))
    from adapters import engine
    from native_baseline import native_module
    from evidence_ledger import EvidenceLedger
    from asrs_snapshot import evaluate_snapshot_candidates
    from advisor_plan import candidate_choices
    from observation_helpers import action_key
    from cdea_actions import validated_arguments
    from runtime.core import StepRecord

    plan=read(runs/"plan.json")
    totals=Counter()
    with engine(frozen) as runtime:
        native=native_module(frozen)
        rules=runtime.component.load_rules()
        def evaluate(ledger,proposals=()):
            return evaluate_snapshot_candidates(ledger,proposals,runtime.component,rules,observable=True)
        for item in plan["assignments"]:
            case=item["case"]
            system,category,_=case.split("/")
            registry=native.build_tool_registry(native.create_k8s_tools(str(frozen/"benchmark"/case),
                system=native.TOOL_SYSTEM[system],fault_category=category))
            for arm in ("native_cdea","native_asrs","native_cdea_asrs"):
                path=runs/case/arm
                trace=read(path/"trace.json")
                result=read(path/"result.json")
                rows=read(path/"observations.json")
                entries=read(path/"ledger.json")
                events=read(path/"reviews.json")
                ledger=EvidenceLedger(trace["metadata"]["namespace"])
                terminal=events[-1] if events else {}
                draft=terminal.get("draft") or {}
                proposals=draft.get("top_3_predictions",[]) or result.get("predictions",[])
                lead=(proposals[0]["root_cause"]+"@"+proposals[0]["fault_object"]) if proposals else None
                automatic=[]
                for row,entry in zip(rows,entries,strict=True):
                    is_auto=row["step"]<0
                    if is_auto:
                        old=evaluate(ledger)
                        old_lead=findings(evaluate(ledger,proposals)).get(lead,{})
                        pool=candidate_choices(old,ledger,registry,max(0,plan["settings"]["tools"]-len(ledger.entries)))
                        key=action_key(row["tool"],validated_arguments(row["tool"],row["arguments"],registry,ledger.namespace)
                                       or row["arguments"])
                        matching=[c for c in pool[1] if action_key(c.tool,c.arguments)==key] if pool else []
                    step=StepRecord(step_id=row["step"],prompt="",raw_model_output="",
                        action_type="tool",action_name=row["tool"],action_input=row["arguments"],
                        observation=row["observation"],error=row["error"])
                    ledger.append(step)
                    if ledger.entries[-1]!=entry:
                        raise ValueError("Archived receipt cannot be reconstructed exactly")
                    if not is_auto:
                        continue
                    new=evaluate(ledger)
                    before,after=findings(old),findings(new)
                    shared=before.keys()&after.keys()
                    transitions=Counter(before[c][k]+"->"+after[c][k]
                        for c in shared for k in "BMLX" if before[c][k]!=after[c][k])
                    new_lead=findings(evaluate(ledger,proposals)).get(lead,{})
                    before_info={c.identity:readiness(i) for c,i in old}
                    after_info={c.identity:readiness(i) for c,i in new}
                    changed_readiness=sum(before_info[c]!=after_info[c] for c in shared)
                    obs_changes=bool(transitions or after.keys()-before.keys() or before.keys()-after.keys()
                                     or changed_readiness)
                    lead_changes=old_lead!=new_lead
                    role="declared_test" if any(c.condition_groups or c.decision_groups or c.competition_groups for c in matching) else "discovery_or_context" if matching else "post_submit_or_not_in_presubmit_pool"
                    record={"tool":row["tool"],"role":role,"observed":row["status"]=="observed",
                            "characters":len(row["observation"]),"condition_transitions":dict(transitions),
                            "new_candidates":len(after.keys()-before.keys()),"removed_candidates":len(before.keys()-after.keys()),
                            "changed_semantic_readiness":changed_readiness,
                            "observable_state_changed":obs_changes,"retrospective_terminal_lead_changed":lead_changes}
                    automatic.append(record)
                    totals["automatic_reads"]+=1
                    totals["automatic_reads_with_state_change"]+=int(obs_changes)
                    totals["automatic_reads_with_terminal_lead_change"]+=int(lead_changes)
                    totals["automatic_chars"]+=record["characters"]
                    totals["unchanged_state_chars"]+=0 if obs_changes else record["characters"]
                recovery=None
                if terminal and result["status"]=="abstain":
                    gate=terminal.get("asrs_decision") or {}
                    remaining=(terminal.get("candidate_state") or {}).get("remaining") or {}
                    recovered=continuation(evaluate(ledger,proposals),lead,ledger,registry,gate,
                        remaining_tools=remaining.get("tools",0),
                        remaining_models=remaining.get("models",0),previous_version=None)
                    terminal_candidates=evaluate(ledger,proposals)
                    detail=next((d for candidate,d in terminal_candidates if candidate.identity==lead),{})
                    # Only fixed structural codes; no names, raw text, labels,
                    # model responses or private arguments leave the archive.
                    import re
                    def safe_code(v):
                        return v if isinstance(v,str) and re.fullmatch("[a-z0-9_]{1,100}",v) else None
                    recovery={"eligible":recovered is not None,
                        "unknown_local_conditions":[k for k,v in gate.get("conditions",{}).get(lead,{}).items() if k in "BML" and v=="unknown"],
                        "validator":safe_code(detail.get("validator")),
                        "validator_reason":safe_code(detail.get("reason")),
                        "link_limit":safe_code(detail.get("link_limit")),
                        "declared_offer_counts":{k:len(detail.get(k) or []) for k in
                            ("next_checks","graded_binding_next_checks","semantic_source_checks")},
                        "observed_tool_types":dict(Counter(e["tool"] for e in ledger.entries if e["status"]=="observed")),
                        "terminal_semantic_status":safe_code((terminal.get("performance_semantic_shadow") or {}).get("status")),
                        "terminal_semantic_verdict":safe_code((terminal.get("performance_semantic_shadow") or {}).get("comparative_verdict"))}
                    if detail.get("validator")=="snapshot_service":
                        # Load the proposed validator separately; retain the
                        # exact frozen candidate evaluation for the comparison.
                        from importlib.util import spec_from_file_location,module_from_spec
                        from unittest.mock import patch
                        spec=spec_from_file_location("proposed_service_validator",
                            (Path(__file__).resolve().parents[2] / "runtime/stopping/asrs_workload.py"))
                        updated=module_from_spec(spec)
                        spec.loader.exec_module(updated)
                        with patch("asrs_snapshot.service_conditions",updated.service_conditions):
                            amended=evaluate(ledger,proposals)
                        candidate,amended_detail=next((x,d) for x,d in amended if x.identity==lead)
                        amended_recovery=continuation(amended,lead,ledger,registry,gate,
                            remaining_tools=remaining.get("tools",0),
                            remaining_models=remaining.get("models",0),previous_version=None)
                        recovery["service_inventory_replay"]={
                            "inventory_resource_types":dict(Counter(e["args"].get("resource_type","unknown")
                                for e in ledger.entries if e["tool"]=="GetResources" and e["status"]=="observed")),
                            "exact_service_anchor_count":len(updated.service_inventory_refs(ledger,lead.split("@app/",1)[1])) if "@app/" in lead else 0,
                            "previously_eligible":recovered is not None,
                            "updated_eligible":amended_recovery is not None,
                            "conditions_unchanged":dict(candidate.conditions)==gate.get("conditions",{}).get(lead,{})}
                    if detail.get("validator")=="snapshot_performance_context":
                        # Audit the actual comparative response against its
                        # original prompt packet, not the current reconstruction.
                        from hashlib import sha256
                        from performance_semantic_review import digest
                        from semantic_response_normalization import normalize_response
                        journal=[json.loads(line) for line in (path/"model.jsonl").read_text().splitlines() if line.strip()]
                        semantic_rows=[]
                        for request in journal:
                            if request.get("request_kind")!="performance_semantic_shadow":
                                continue
                            prompt=request["prompt"]
                            assert sha256(prompt.encode()).hexdigest()==request["prompt_sha256"]
                            packet=json.loads(prompt.rsplit("\n",1)[-1])
                            assert packet["packet_id"]==request["packet_id"]==digest({k:v for k,v in packet.items() if k!="packet_id"})
                            response=None
                            try:
                                response=json.loads(request.get("text") or "")
                            except (TypeError,ValueError):
                                pass
                            validated=normalize_response(packet,response) if request.get("status")=="received" and request.get("finish_reason")=="stop" else None
                            semantic_rows.append({
                                "source_count":len(packet["sources"]),
                                "source_chars":sum(len(s["text"]) for s in packet["sources"]),
                                "binding_receipt_count":len(packet["binding_refs"]),
                                "optional_context_count":len(packet["optional_context"]["observations"]),
                                "conflicting_optional_requests":packet["optional_context"]["conflicting_requests_withheld"],
                                "omitted_optional_observations":packet["optional_context"]["additional_observations_omitted"],
                                "response_validated":validated is not None,
                                "comparative_verdict":safe_code((validated or {}).get("comparative_verdict")),
                                "unknown_files":(validated or {}).get("unknown_source_count"),
                                "code_indication_count":len(validated["code_indication_refs"]) if validated is not None else None,
                                "reviewed_files":(validated or {}).get("reviewed_source_count"),
                                "input_tokens":(request.get("usage") or {}).get("prompt_tokens"),
                                "output_tokens":(request.get("usage") or {}).get("completion_tokens")})
                        recovery["semantic_request_audit"]=semantic_rows
                    totals["abstentions"]+=1
                    totals["eligible_model_directed_continuation"]+=int(recovered is not None)
                print(json.dumps({"acquisition_value_row":{"case":case,"arm":arm,
                    "automatic_reads":automatic,"terminal_recovery":recovery}}))
    print(json.dumps({"acquisition_value_audit":{"totals":dict(totals),
        "scope":"observed_state_delta_not_proof_of_tool_utility_or_future_accuracy",
        "new_model_requests":0,"new_tool_calls":0,"label_reads":0}}))


if __name__=="__main__":
    p=argparse.ArgumentParser()
    p.add_argument("--frozen",type=Path,required=True)
    p.add_argument("--runs",type=Path,required=True)
    a=p.parse_args()
    audit(a.frozen.resolve(),a.runs.resolve())
