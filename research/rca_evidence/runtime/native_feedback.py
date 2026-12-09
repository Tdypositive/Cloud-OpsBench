"""Persistent ASRS continuation context; not an acquisition or stopping policy.

An already issued hold is kept visible until another submission event.
The original decision is historical, not a new gate. Refresh only the
local code facts from actually acquired observations. Never infer an
action from malformed model output or increase the shared budget.
"""
from copy import deepcopy
import json
from native_stop_recovery import evidence_version

MARKER="## ASRS held-draft obligations"
FORMAT_MARKER="## ASRS native output protocol"
SCOPE="model_directed_investigation_not_tool_selection"


def invalid_reason(step):
    if step is None or step.action_type!="invalid":
        return None
    error=step.error or ""
    for prefix,code in (
        ("Expected exactly one Action and Action Input block","missing_action_blocks"),
        ("Action Input is not a valid object","invalid_json_object"),
        ("Action Input must be one JSON object with no trailing text","invalid_object_or_trailing_text")):
        if error.startswith(prefix):
            return code
    return None


def local_facts(ledger,proposal):
    """Current input prerequisites, not an action recommendation or gate."""
    from asrs_code_defect import CAUSES as CODE,code_conditions
    from asrs_performance import APP_CAUSES,performance_conditions
    cause=proposal["root_cause"]
    if not proposal["fault_object"].startswith("app/"):
        return None
    if cause in CODE:
        candidate,info=code_conditions(ledger,proposal,observable=True)
        from code_semantic_review import prepare_packet
        scope=info.get("code_source_scope") or {}
    elif cause in APP_CAUSES:
        candidate,info=performance_conditions(ledger,proposal,observable=True)
        if cause=="pod_cpu_overload":
            from performance_semantic_review import prepare_packet
        else:
            prepare_packet=None
        scope=info.get("performance_code_scope") or {}
    else:
        return None
    status=(prepare_packet(ledger,candidate,info)["status"] if prepare_packet else
            "no_implemented_semantic_comparator")
    current={"conditions":dict(candidate.conditions),"source_scope":scope.get("status"),
             "listed_files":scope.get("listed_count"),"observed_files":scope.get("observed_count"),
             "effect_context":info.get("code_effect_context_status"),
             "semantic_input_status":status,
             "qualification":"local_facts_only_not_stop_decision"}
    if any(v in {"refuted","conflict"} for v in candidate.conditions.values()):
        current["prerequisite_state"]="inconsistent_or_refuted"
    elif candidate.conditions["B"]!="supported":
        current["prerequisite_state"]="object_identity_unresolved"
    elif status in {"ready_for_code_comparison","ready_for_semantic_review"}:
        current["prerequisite_state"]="semantic_inputs_ready_not_acceptance"
    else:
        current["prerequisite_state"]="semantic_inputs_unready_or_unsupported"
    return current


class HeldFeedback:
    def __init__(self):
        self.event_count=0
        self.original=None
        self.candidate=None
        self.version=None
        self.last_refresh=None

    def render(self,state,ledger,events,pending):
        # A new valid submission always retires the previous episode.
        # New pending feedback is still delivered exactly as issued.
        if len(events)!=self.event_count:
            self.event_count=len(events)
            self.original=self.candidate=self.version=self.last_refresh=None
        if pending:
            if pending.get("scope")==SCOPE and events:
                lead=events[-1].get("lead_candidate") or {}
                if all(isinstance(lead.get(k),str) and lead[k] for k in ("root_cause","fault_object")):
                    self.original=deepcopy(pending)
                    self.candidate={k:lead[k] for k in ("root_cause","fault_object")}
                    self.version=evidence_version(ledger)
            return "\n\n## ASRS diagnostic feedback\n"+json.dumps(pending,ensure_ascii=False)
        if self.original is None:
            return ""
        version=evidence_version(ledger)
        detail={"issued_obligations":self.original.get("evidence_obligations",[]),
                "proposed_object":self.candidate["fault_object"],
                "issued_unresolved_local_conditions":self.original.get("unresolved_local_conditions",[]),
                "observations_changed_since_hold":version!=self.version,
                "scope":"previous_hold_not_new_acceptance_or_tool_selection",
                "instruction":"Use current_local_facts when available. Object identity is a prerequisite for semantic review; source completion alone cannot resolve a missing identity. Do not repeat completed reads or resubmit an unchanged insufficient draft. Reconsider a contradicted diagnosis. Earlier obligations describe the last hold, not a new gate; choose your own actions."}
        if self.last_refresh is None or self.last_refresh[0]!=version:
            current=local_facts(ledger,self.candidate)
            self.last_refresh=(version,current)
        if self.last_refresh[1] is not None:
            detail["current_local_facts"]=self.last_refresh[1]
        suffix="\n\n"+MARKER+"\n"+json.dumps(detail,ensure_ascii=False)
        reason=invalid_reason(state.history[-1] if state.history else None)
        if reason:
            suffix+="\n\n"+FORMAT_MARKER+"\n"+(
                "The preceding diagnostic output failed the existing native parser ("+reason+"). "
                "No action was executed. Emit a concise Thought followed by one Action: <registered action name> "
                "and one Action Input: <JSON object>, on their own lines. Use the existing action schema. "
                "Do not output a standalone report, Markdown fence, extra action or trailing text. "
                "This is a format correction, not evidence or authorization to stop.")
        return suffix
