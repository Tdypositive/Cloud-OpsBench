"""Native-loop CDEA acquisition, shared by the CDEA-only and combined arms.

Rank independently admitted validator batches over the complete actual
ledger. Perform at most one additional read per new native observation,
then expose the receipt in the next diagnostic prompt. No Submit handling,
semantic review, root-cause acceptance, or ASRS stopping control here.
"""
from advisor_plan import candidate_choices
from asrs_snapshot import evaluate_snapshot_candidates
from cdea import advice_decision
from cdea_actions import validated_arguments
from observation_helpers import action_key
from asrs_runtime_plan import execute_planned_read


class NativeCDEA:
    def __init__(self,ledger,tools,registry,component,rules):
        self.ledger,self.tools,self.registry=ledger,tools,registry
        self.component,self.rules=component,rules
        self.records=[]
        self.last_native_ref=None
        self.observed_receipts=set()

    def advance(self,remaining_models):
        # No acquisition without a new actual native observation. Negative
        # IDs belong to automatic reads, not fresh model-directed steps.
        latest=self.ledger.entries[-1] if self.ledger.entries else None
        if (not latest or latest["step"]<=0 or latest["status"]!="observed"
                or latest["step"]==self.last_native_ref):
            return None
        self.last_native_ref=latest["step"]
        receipt=(action_key(latest["tool"],latest["args"]),latest["observation_sha256"])
        if receipt in self.observed_receipts:
            return None
        self.observed_receipts.add(receipt)
        record={"source_step":self.last_native_ref,"status":"no_admitted_read","read":None}
        self.records.append(record)
        if remaining_models<1 or self.tools.remaining<=0:
            record["status"]="budget"
            return None
        evaluated=evaluate_snapshot_candidates(self.ledger,[],self.component,self.rules,observable=True)
        planned=candidate_choices(evaluated,self.ledger,self.registry,self.tools.remaining)
        if planned is None:
            return None
        question,checks,refs=planned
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
