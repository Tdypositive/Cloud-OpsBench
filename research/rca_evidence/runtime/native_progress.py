"""Advisory recovery from stagnant native diagnostic action sequences.

CDEA-only context guidance; never stops, fabricates a read, changes a
candidate, or credits a skill selection as diagnostic evidence. Trigger
on repeated failed/invalid actions, repeated symptom selection, or a
bounded interval without a novel observed receipt. Novel receipts reset
the local detector, including automatic reads. Identical receipt reuse
does not reset it. A separate question clock survives receipt changes.
"""
import json
from native_stop_recovery import evidence_version

MARKER="## CDEA investigation progress"
NO_PROGRESS_INTERVAL=6
QUESTION_FIELDS = ("goal", "window", "entry", "target", "dimension")
FINISHED_LOG_INPUTS = ("observed_for_comparison", "attempted_unavailable")


def question_key(q):
    """Identity of a comparison, independent of evidence and diagnostic budget."""
    return tuple(q.get(field) for field in QUESTION_FIELDS)


def tracks_diagnostic_question(q):
    """Acquiring logs can close an input goal, but not a causal comparison."""
    return (q.get("goal") == "request_effect_association"
            or q.get("log_input_status") not in FINISHED_LOG_INPUTS)


class NativeProgress:
    def __init__(self):
        self.question_clocks = {}
        self.question_events = []
        self.version=None
        self.seen_skills=set()
        self.attempts={}
        self.invalid_streak=0
        self.last_step=0
        self.steps_without_evidence=0
        self.reuses_without_evidence=0
        self.warning=None

    def stalled_questions(self):
        return {key for key, (_, _, stalled) in self.question_clocks.items() if stalled}

    def question_guidance(self, step, acquisition):
        """Track unresolved comparisons independently, after automatic reads.

        Distinct receipt IDs, additional files and elapsed budget do not by
        themselves establish a new diagnostic state. Never initiate recovery,
        suppress a native action, or change stopping on this signal.
        """
        from cdea_diagnostic_goals import diagnostic_questions
        questions = diagnostic_questions(acquisition.ledger, acquisition.registry)
        current = {}
        stalled = set()
        evaluated = acquisition._evaluated_local() if questions else ()
        for q in questions:
            if not tracks_diagnostic_question(q):
                continue
            key = question_key(q)
            signature = question_signature(q, evaluated)
            prior = self.question_clocks.get(key)
            changed = prior is None or prior[0] != signature or step < prior[1]
            since = step if changed else prior[1]
            if changed or (step - since >= NO_PROGRESS_INTERVAL and not prior[2]):
                self.question_events.append({"step":step, "question":key, "since":since,
                    "state":"changed" if changed else "unchanged_interval"})
            if step - since >= NO_PROGRESS_INTERVAL and q.get("log_input_status") not in FINISHED_LOG_INPUTS:
                # Legacy/focused text is emitted every stalled turn. The retained
                # association instead reaches the stateful one-shot handoff.
                stalled.add(q["goal"])
            current[key] = (signature, since, step - since >= NO_PROGRESS_INTERVAL)
        self.question_clocks = current
        if not stalled:
            return ""
        return ("\n\n## CDEA unresolved comparison progress\n"
                + ", ".join(sorted(stalled))
                + ": the tracked comparison has not changed across several actions. "
                  "Identify what result would actually distinguish the remaining explanations. "
                  "Avoid unrelated file or service expansion without an independent signal. "
                  "If that contrast is unobservable, preserve uncertainty and focus on other "
                  "grounded questions. This reminder neither requires nor blocks submission.")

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


def question_signature(q, evaluated):
    """Only scope changes, input availability and relevant local test outcomes."""
    origins = q.get("node_comparison", {}).get("origins", {})
    scopes = set(q.get("latency_scopes", ())) | set(origins)
    for name in (q.get("entry"), q.get("target")):
        if name:
            scopes.add(name if "/" in name else "app/" + name)
    tests = sorted((c.identity, c.binding.verdict, c.mechanism.verdict, c.linkage.verdict)
                   for c, info in evaluated if info.get("candidate_source") == "observed"
                   and c.identity.partition("@")[2] in scopes)
    placement = q.get("placement", {})
    state = {k:q.get(k) for k in ("node_comparison", "placement_status", "latency_scopes",
             "log_input_status", "source_input_status", "configuration_observed",
             "distinct_request_operations")}
    if q.get("goal") == "request_effect_association":
        # Log acquisition does not by itself change the request linkage.
        state.pop("log_input_status")
    inputs = {k:placement.get(k) for k in ("labels_observed", "nodes_observed")}
    observation = q.get("observability", {})
    return json.dumps([state, inputs, tests, observation.get("direct_discriminators"),
                       observation.get("placement_acquisition")], sort_keys=True)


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
