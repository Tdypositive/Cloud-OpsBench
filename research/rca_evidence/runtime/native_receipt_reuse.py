"""Receipt reuse for immutable source and log reads in the native CDEA arm.

These four Cloud-OpsBench tools read the fixed case directory / captured
cache, not a live cluster. Do not extend reuse to changing observations
without an explicit snapshot identity contract.

The native executor sees the original request. A duplicate is recorded as
an internal receipt reference, not a new tool read or independent evidence.
The original observation stays byte-for-byte in the ledger and prompt.
"""
from dataclasses import replace
from hashlib import sha256
import json

from cdea_actions import validated_arguments

STATIC_READS=frozenset({"GetSourceCode","ListCodeFiles","GetRecentLogs","GetErrorLogs"})
# Stagnation is advisory, not a correctness-independent stopping rule.
# The common finite model/tool budgets remain the execution boundaries.
REUSE_STALL_WARNING=4


def reusable_receipt(ledger,registry,tool,args):
    if tool not in STATIC_READS or validated_arguments(tool,args,registry,ledger.namespace) is None:
        return None
    # Exact original argument identity; do not infer aliases, defaults or
    # equivalent time windows from text or from different tool requests.
    rows=[e for e in ledger.entries if e["tool"]==tool and e["args"]==args]
    if not rows or any(e["status"]!="observed" or e["error"] for e in rows):
        return None
    if len({e["observation_sha256"] for e in rows})!=1:
        return None
    first=rows[0]
    raw=ledger.raw(first["step"])
    if not isinstance(raw,str) or not raw.strip() or sha256(raw.encode()).hexdigest()!=first["observation_sha256"]:
        return None
    return first


class NativeReceiptReuse:
    """Wrap only model-directed native execution; never intercept auto reads."""
    def __init__(self,executor,ledger,registry,hooks):
        self.executor,self.ledger,self.registry,self.hooks=executor,ledger,registry,hooks
        self.pending=None
        self.records=[]
        self._reuse_streak=0
        self._receipt_version=None

    def execute(self,action_name,action_input):
        if self.pending is not None:
            raise RuntimeError("Unconsumed receipt reuse")
        source=reusable_receipt(self.ledger,self.registry,action_name,action_input)
        if source is None:
            self._reuse_streak=0
            return self.executor.execute(action_name,action_input)
        from native_cdea_acquisition import cdea_evidence_version
        version=cdea_evidence_version(self.ledger,self.registry)
        self._reuse_streak=self._reuse_streak+1 if version==self._receipt_version else 1
        self._receipt_version=version
        self.pending={"requested_tool":action_name,"requested_arguments":action_input,
                      "source_step":source["step"],"observation_sha256":source["observation_sha256"]}
        ref=("native Step " if source["step"]>0 else "recorded CDEA receipt ")+str(source["step"])
        message=("Identical immutable snapshot observation already available at "+ref+
                 ". No new tool execution or evidence. Use the original observation already in this prompt; "
                 "do not repeat this exact read. Investigate a different unresolved question or submit if sufficient.")
        if self._reuse_streak>=2:
            message+=(" Repeated immutable reads cannot resolve uncertainty. Choose a genuinely different "
                      "registered investigation or use the normal Submit protocol if supported.")
        if self._reuse_streak>=REUSE_STALL_WARNING:
            message+=(" Investigation has stalled on previously observed data. Reassess the unresolved "
                      "mechanism and alternative explanations. Continue with genuinely new evidence when "
                      "necessary. This warning is not a stopping or acceptance decision.")
        return {"success":True,"observation":message,"error":None,"latency":0.0}

    def before_action(self,state,action_name,action_input):
        return self.hooks.before_action(state,action_name,action_input)

    def after_action(self,state,step):
        if self.pending is None:
            self._reuse_streak=0
            return self.hooks.after_action(state,step)
        row=self.pending
        self.pending=None
        if (step.action_type!="tool" or step.action_name!=row["requested_tool"]
                or step.action_input!=row["requested_arguments"] or step.error):
            raise RuntimeError("Receipt reuse and native step disagree")
        row["consecutive_reuses"]=self._reuse_streak
        if self._reuse_streak>=REUSE_STALL_WARNING:
            row["stagnation_warning"]=True
            # Never stop solely on repetition; an untried material
            # investigation or a subsequent valid Submit may remain.
        self.records.append(dict(row,step=step.step_id))
        # Do not append a synthetic observation to the evidence ledger.
        return replace(step,action_type="internal",action_name="ReuseObservation",
                       action_input=row)


def verify_reuse(trace,ledger,expected,*,cdea):
    """Validate original receipt identities using the preserved raw ledger."""
    source={e["step"]:e for e in ledger}
    steps={s["step_id"]:s for s in trace["steps"]}
    reused=[s for s in trace["steps"] if s["action_type"]=="internal"
            and s["action_name"]=="ReuseObservation"]
    if (reused and not cdea) or len(reused)!=expected:
        raise ValueError("Receipt reuse count or arm mismatch")
    for s in reused:
        args=s.get("action_input") or {}
        e=source.get(args.get("source_step"))
        if (e is None or e["status"]!="observed" or e.get("error")
                or e["tool"] not in STATIC_READS or e["tool"]!=args.get("requested_tool")
                or e["args"]!=args.get("requested_arguments")
                or e["observation_sha256"]!=args.get("observation_sha256")
                or s["step_id"] in source
                or (e["step"]>0 and (e["step"]>=s["step_id"] or steps[e["step"]]["action_type"]!="tool"))):
            raise ValueError("Invalid source-bound reused observation")
        # The actual diagnostic prompt must contain the original receipt,
        # not merely a pointer to inaccessible storage.
        prompt=s.get("prompt") or ""
        if e["step"]>0:
            raw=steps[e["step"]].get("observation")
            if not isinstance(raw,str) or raw not in prompt:
                raise ValueError("Reused native evidence not visible in diagnostic prompt")
        else:
            marker="## Recorded CDEA automatic observations\n"
            if marker not in prompt:
                raise ValueError("Reused automatic evidence not visible in diagnostic prompt")
            visible=json.loads(prompt.rsplit(marker,1)[1])
            matches=[r for r in visible if r.get("ref")==e["step"]
                     and r.get("tool")==e["tool"] and r.get("arguments")==e["args"]]
            if len(matches)!=1:
                raise ValueError("Reused automatic receipt identity missing in diagnostic prompt")
            raw=matches[0].get("observation")
        if not isinstance(raw,str) or sha256(raw.encode()).hexdigest()!=e["observation_sha256"]:
            raise ValueError("Visible original receipt changed")
    return len(reused)
