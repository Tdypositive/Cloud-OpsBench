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
                "instruction":"Continue resolving the held draft using the actual current observations. Do not resubmit an unchanged insufficient draft or repeat completed reads. Earlier obligations describe the last hold, not a new gate."}
        if self.last_refresh is None or self.last_refresh[0]!=version:
            current=None
            from asrs_code_defect import CAUSES,code_conditions
            if self.candidate["root_cause"] in CAUSES and self.candidate["fault_object"].startswith("app/"):
                candidate,info=code_conditions(ledger,self.candidate,observable=True)
                scope=info.get("code_source_scope") or {}
                current={"conditions":dict(candidate.conditions),"source_scope":scope.get("status"),
                         "listed_files":scope.get("listed_count"),"observed_files":scope.get("observed_count"),
                         "effect_context":info.get("code_effect_context_status"),
                         "qualification":"local_facts_only_not_stop_decision"}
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
