"""Native-loop CDEA acquisition, shared by the CDEA-only and combined arms.

Rank independently admitted validator batches over the complete actual
ledger. Perform at most one additional read per new native observation,
or once per evidence version at a genuine investigation stall, then expose
 the receipt in the next diagnostic prompt. No Submit handling,
semantic review, root-cause acceptance, or ASRS stopping control here.
"""
from advisor_plan import candidate_choices
from asrs_snapshot import evaluate_snapshot_candidates
from cdea import advice_decision
from cdea_actions import validated_arguments
from observation_helpers import action_key
from asrs_runtime_plan import execute_planned_read


def observed_identity(entry,registry,namespace):
    if entry.get("status")!="observed" or entry.get("error"):
        return None
    args=validated_arguments(entry["tool"],entry["args"],registry,namespace)
    if args is None:
        return None
    return action_key(entry["tool"],args),entry["observation_sha256"]


def new_native_receipt(ledger,registry):
    """A native read of an already acquired snapshot receipt adds no trigger.

    Compare with ALL earlier observed receipts, including automatic reads.
    Changed content is new evidence, and errors or invalid scopes do not
    create an observation identity. Canonicalize only existing registered
    tool schema aliases/defaults, not guessed equivalences.
    """
    if not ledger.entries or ledger.entries[-1]["step"]<=0:
        return False
    current=observed_identity(ledger.entries[-1],registry,ledger.namespace)
    return current is not None and not any(
        observed_identity(e,registry,ledger.namespace)==current for e in ledger.entries[:-1])


class NativeCDEA:
    def __init__(self,ledger,tools,registry,component,rules):
        self.ledger,self.tools,self.registry=ledger,tools,registry
        self.component,self.rules=component,rules
        self.records=[]
        self.last_native_ref=None
        self.recovery_versions=set()
        self.consumed_comparison_receipts=set()

    def advance(self,remaining_models):
        # No acquisition without a new actual native observation. Negative
        # IDs belong to automatic reads, not fresh model-directed steps.
        latest=self.ledger.entries[-1] if self.ledger.entries else None
        if (not latest or latest["step"]<=0 or latest["status"]!="observed"
                or latest["step"]==self.last_native_ref):
            return None
        self.last_native_ref=latest["step"]
        if not new_native_receipt(self.ledger,self.registry):
            self.records.append({"source_step":self.last_native_ref,
                                 "status":"no_new_observed_receipt","read":None})
            return None
        record={"source_step":self.last_native_ref,"status":"no_admitted_read","read":None}
        self.records.append(record)
        return self._acquire(record,remaining_models,recovery=False)

    def advance_reused_comparison(self,step,remaining_models):
        """One fresh scoped comparison read after actual reuse of our latest receipt.

        The model has elected to inspect that observation. Its reuse adds
        no evidence itself; consume the preceding automatic receipt once.
        Replan from the real ledger and retain the ordinary validator priority.
        Never recurse, cross scopes or continue on an invalid/failed action.
        """
        if (step is None or step.action_type!="internal" or step.action_name!="ReuseObservation"
                or step.error or not isinstance(step.action_input,dict)):
            return None
        args=step.action_input
        latest=self.ledger.entries[-1] if self.ledger.entries else None
        if (not latest or type(args.get("source_step")) is not int or latest["step"]>=0
                or latest["step"]!=args["source_step"] or latest["step"] in self.consumed_comparison_receipts
                or latest["status"]!="observed" or latest.get("error")
                or latest["tool"]!=args.get("requested_tool") or latest["args"]!=args.get("requested_arguments")
                or latest["observation_sha256"]!=args.get("observation_sha256")):
            return None
        previous=next((r for r in reversed(self.records)
                       if r.get("read") and r["read"].get("receipt",{}).get("step")==latest["step"]),None)
        app=latest["args"].get("app_name")
        if (not previous or previous.get("acquisition_scope")!="semantic_comparison_input_not_causal_proof"
                or not isinstance(app,str) or not app):
            return None
        self.consumed_comparison_receipts.add(latest["step"])
        record={"source_step":self.last_native_ref,"trigger":"reused_comparison_receipt",
                "comparison_source_ref":latest["step"],"status":"no_admitted_read","read":None}
        self.records.append(record)
        return self._acquire(record,remaining_models,recovery=False,comparison_app=app)

    def recover(self,reason,remaining_models):
        # Format failures need protocol guidance, not a new observation.
        # A recovery attempt cannot recursively trigger itself. The next
        # recovery requires a fresh detector warning and evidence version.
        if reason not in {"extended_investigation_without_new_evidence",
                          "repeated_symptom_selection_without_new_evidence",
                          "repeated_failed_request_without_new_evidence"}:
            return None
        from native_stop_recovery import evidence_version
        version=evidence_version(self.ledger)
        if not version or version in self.recovery_versions:
            return None
        self.recovery_versions.add(version)
        record={"source_step":self.last_native_ref,"trigger":"investigation_stall",
                "progress_reason":reason,"status":"no_admitted_read","read":None}
        self.records.append(record)
        return self._acquire(record,remaining_models,recovery=True)

    def _acquire(self,record,remaining_models,*,recovery,comparison_app=None):
        if remaining_models<1 or self.tools.remaining<=0:
            record["status"]="budget"
            return None
        evaluated=evaluate_snapshot_candidates(self.ledger,[],self.component,self.rules,observable=True)
        from cdea_workload_discovery import aggregate_only_discovery_targets
        deferred=aggregate_only_discovery_targets(evaluated)
        record["deferred_aggregate_discovery_count"]=len(deferred)
        planned=candidate_choices(evaluated,self.ledger,self.registry,self.tools.remaining,
                                  defer_aggregate_only_discovery=True)
        from native_semantic_acquisition import prefer_semantic_inputs
        from asrs_code_defect import listed_source_inquiries,oom_source_inquiries
        planned=prefer_semantic_inputs(planned,evaluated,self.ledger,self.registry,self.tools.remaining,
                                       scoped_source_offers=listed_source_inquiries(self.ledger)+oom_source_inquiries(self.ledger))
        if planned is None:
            return None
        question,checks,refs=planned
        if comparison_app is not None:
            # Do not bypass a higher-priority native validator plan, and
            # never select a subset that cannot finish its current batch.
            checks=[c for c in checks if c.role=="semantic_comparison_input"
                    and c.arguments.get("app_name")==comparison_app]
            available={c.signature for c in checks}
            checks=[c for c in checks if any(goal<=available and len(goal)<=self.tools.remaining
                                            for _,goal in c.read_groups)]
            if not checks:
                record["status"]="no_reachable_scoped_comparison_batch"
                return None
        if recovery:
            # Only typed validator obligations or complete displayed-source
            # inputs are recovery goals. Do not expand speculative discovery.
            checks=[c for c in checks if c.condition_groups or c.decision_groups
                    or c.competition_groups or c.role=="semantic_comparison_input"]
            if not checks:
                record["status"]="no_material_recovery_goal"
                return None
            # Removing discovery must not make a joint goal look reachable.
            available={c.signature for c in checks}
            checks=[c for c in checks if any(goal<=available and len(goal)<=self.tools.remaining
                                            for _,goal in c.read_groups)]
            if not checks:
                record["status"]="no_reachable_recovery_batch"
                return None
        record["acquisition_scope"]=("semantic_comparison_input_not_causal_proof"
            if all(c.role=="semantic_comparison_input" for c in checks)
            else "declared_native_tests_or_scoped_discovery")
        decision=advice_decision(question,checks,self.tools.remaining,"cdea")
        record["decision"]=decision
        chosen=next((check for check in checks if check.signature==decision.get("selected")),None)
        if chosen is None:
            return None
        args=validated_arguments(chosen.tool,chosen.arguments,self.registry,self.ledger.namespace)
        observed={e["step"] for e in self.ledger.entries if e["status"]=="observed"}
        prior=set()
        for e in self.ledger.entries:
            canonical=validated_arguments(e["tool"],e["args"],self.registry,self.ledger.namespace)
            if canonical is not None:
                prior.add(action_key(e["tool"],canonical))
        if (args is None or not chosen.evidence_refs or not set(chosen.evidence_refs)<=observed
                or action_key(chosen.tool,args) in prior):
            record["status"]="selected_action_not_currently_admissible"
            return None
        from shared_gap_loop import append_observation
        read=execute_planned_read(self.ledger,self.tools,{"tool":chosen.tool,"arguments":args},
                                  append=append_observation)
        record.update(status=read["status"],read=read)
        return read
