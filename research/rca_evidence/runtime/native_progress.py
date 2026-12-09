"""Advisory recovery from stagnant native diagnostic action sequences.

CDEA-only context guidance; never stops, fabricates a read, changes a
candidate, or credits a skill selection as diagnostic evidence. Trigger
on repeated failed/invalid actions, repeated symptom selection, or a
bounded interval without a novel observed receipt. Novel receipts reset
the local detector, including automatic reads. Identical receipt reuse
does not reset it.
"""
import json
from native_stop_recovery import evidence_version

MARKER="## CDEA investigation progress"
NO_PROGRESS_INTERVAL=6


class NativeProgress:
    def __init__(self):
        self.version=None
        self.seen_skills=set()
        self.attempts={}
        self.invalid_streak=0
        self.last_step=0
        self.steps_without_evidence=0
        self.reuses_without_evidence=0
        self.warning=None

    def update(self,state,ledger,registry=None):
        if registry is None:
            version=evidence_version(ledger)
        else:
            from native_cdea_acquisition import cdea_evidence_version
            version=cdea_evidence_version(ledger,registry)
        if version!=self.version:
            self.version=version
            self.seen_skills=set()
            self.attempts={}
            self.invalid_streak=0
            self.warning=None
            self.last_step=len(state.history)
            self.steps_without_evidence=0
            self.reuses_without_evidence=0
            return None
        if len(state.history)==self.last_step:
            return self.warning
        for step in state.history[self.last_step:]:
            kind=step.action_type
            name=step.action_name
            args=step.action_input or {}
            self.warning=None
            self.steps_without_evidence+=1
            if name=="SelectSymptom" and kind=="internal" and not step.error:
                skill=args.get("symptom_id")
                if isinstance(skill,str):
                    if skill in self.seen_skills:
                        self.warning="repeated_symptom_selection_without_new_evidence"
                    self.seen_skills.add(skill)
                self.invalid_streak=0
            elif kind=="internal" and name=="ReuseObservation" and not step.error:
                self.reuses_without_evidence+=1
                self.invalid_streak=0
                if self.reuses_without_evidence>=2:
                    self.warning="repeated_receipt_reuse_without_new_evidence"
            elif kind=="invalid":
                self.invalid_streak+=1
                if self.invalid_streak>=2:
                    self.warning="repeated_invalid_diagnostic_output"
            elif step.error:
                key=json.dumps([name,args],sort_keys=True,ensure_ascii=False)
                self.attempts[key]=self.attempts.get(key,0)+1
                if self.attempts[key]>=2:
                    self.warning="repeated_failed_request_without_new_evidence"
                self.invalid_streak=0
            else:
                self.invalid_streak=0
            # After the interval, preserve the reminder on every unchanged
            # evidence prefix rather than dropping it between multiples of six.
            # Keep the existing generic recovery trigger (the acquisition
            # controller itself admits at most one recovery per version).
            if self.steps_without_evidence>=NO_PROGRESS_INTERVAL and self.warning in {
                    None,"repeated_receipt_reuse_without_new_evidence"}:
                self.warning="extended_investigation_without_new_evidence"
        self.last_step=len(state.history)
        return self.warning


def guidance(reason):
    messages={
        "extended_investigation_without_new_evidence":
            "Several diagnostic actions have produced no new observed evidence. Previously returned immutable data are already visible in the prompt; do not request the same read to inspect it again. ReuseObservation is internal bookkeeping, not a tool to call. Reassess the unresolved mechanism or competing explanation against the existing observations. Choose a materially different scoped investigation if one is needed and available, or use the normal Submit protocol when justified. Do not invent observations or submit solely because this reminder appeared.",
        "repeated_receipt_reuse_without_new_evidence":
            "Repeated reads have only referenced existing immutable observations. Inspect the full original receipts already visible in this prompt rather than requesting them again. ReuseObservation is internal bookkeeping, not a tool to call. Choose a materially different unresolved investigation if needed, or use the normal Submit protocol if the actual evidence warrants it.",
        "repeated_symptom_selection_without_new_evidence":
            "Symptom selection has returned to a previously selected skill without any new observed receipt. Selecting a skill does not verify a diagnosis. Use the active skill to choose a concrete relevant investigation; change skills only if current observations justify it.",
        "repeated_invalid_diagnostic_output":
            "Several diagnostic outputs failed the existing output protocol. Emit exactly one valid Action and Action Input according to that protocol.",
        "repeated_failed_request_without_new_evidence":
            "A failed request has repeated without a new observed receipt. Recheck its scope and arguments against the tool schema and observed identities; use a different material investigation if appropriate."
    }
    return ("\n\n"+MARKER+"\n"+messages[reason]+
            "\nThis is an investigation reminder, not a stopping condition. Preserve all actual evidence and normal submission requirements.")
