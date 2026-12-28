"""Lossless receipt-reference projection for the native CDEA prompt history.

Only exact, successfully observed same-request/same-content copies can be
replaced by a reference to the first full observation in the SAME prompt.
No distinct observation, conflicting receipt or unsuccessful response is
deleted. Verified no-op reuse is rendered as a nonexecutable reference, with
only the latest model thought for that receipt. Full actions and thoughts
remain in the original trace. The evidence ledger and native state are never
mutated. No generated evidence summary is substituted for raw observations.
"""
from dataclasses import replace
from hashlib import sha256
import json

from observation_helpers import response_status


def identity(step):
    if (step.action_type!="tool" or step.error or not isinstance(step.action_name,str)
            or not isinstance(step.action_input,dict) or not isinstance(step.observation,str)
            or response_status(step.observation)!="observed"):
        return None
    return step.action_name,json.dumps(step.action_input,ensure_ascii=False,sort_keys=True)


def project_history(history):
    """Return a prompt-only view and the exact references replaced."""
    hashes={}
    for step in history:
        key=identity(step)
        if key is not None:
            hashes.setdefault(key,set()).add(sha256(step.observation.encode()).hexdigest())
    first, projected, references={},[],[]
    for step in history:
        key=identity(step)
        if key is None or len(hashes[key])!=1:
            projected.append(step)
            continue
        original=first.setdefault(key,step)
        if original is step or original.observation!=step.observation:
            projected.append(step)
            continue
        pointer=f"Identical observation to Step {original.step_id} (same request and exact content); see the complete original above. No independent new evidence."
        # A compact reference must actually reduce the payload. Retain short
        # results and all conflicting results exactly.
        if len(pointer)>=len(step.observation):
            projected.append(step)
            continue
        projected.append(replace(step,observation=pointer))
        references.append({"step":step.step_id,"source_step":original.step_id,
                           "sha256":sha256(step.observation.encode()).hexdigest(),
                           "removed_chars":len(step.observation)-len(pointer)})
    return projected,references


def project_reuse_history(history,ledger):
    """Render verified no-op reuse as references, not executable examples.

    Keep the latest thought for each immutable receipt. Older thoughts on
    the same reused receipt are model text, not tool evidence; the exact
    original history remains in the private trace. Preserve errors and
    unverified or conflicting references unchanged.
    """
    if ledger is None:
        return history,[]
    by_ref={e["step"]:e for e in ledger.entries}
    native={s.step_id:s for s in history}
    matches={}
    for step in history:
        if step.action_type!="internal" or step.action_name!="ReuseObservation" or step.error:
            continue
        args=step.action_input
        if not isinstance(args,dict) or type(args.get("source_step")) is not int:
            continue
        ref=args["source_step"]
        source=by_ref.get(ref)
        if (not source or source["status"]!="observed" or source.get("error")
                or source["tool"]!=args.get("requested_tool") or source["args"]!=args.get("requested_arguments")
                or source["observation_sha256"]!=args.get("observation_sha256")
                or ref==0 or step.step_id in by_ref):
            continue
        raw=ledger.raw(ref)
        if not isinstance(raw,str) or sha256(raw.encode()).hexdigest()!=source["observation_sha256"]:
            continue
        related=[e for e in ledger.entries if e["tool"]==source["tool"] and e["args"]==source["args"]]
        if any(e["status"]!="observed" or e.get("error") or e["observation_sha256"]!=source["observation_sha256"] for e in related):
            continue
        if ref>0 and (ref>=step.step_id or ref not in native or native[ref].action_type!="tool"
                      or native[ref].observation!=raw):
            continue
        matches[step.step_id]=ref
    last={ref:step for step,ref in matches.items()}
    projected,changes=[],[]
    for step in history:
        if step.step_id not in matches:
            projected.append(step)
            continue
        ref=matches[step.step_id]
        message=("Prior read reused the unchanged observation at "+
                 ("native Step " if ref>0 else "automatic receipt ")+str(ref)+
                 ". No new tool evidence; consult that complete observation.")
        thought=step.thought if last[ref]==step.step_id else None
        projected.append(replace(step,action_type="receipt_reference",observation=message,thought=thought))
        changes.append({"step":step.step_id,"source_step":ref,"kind":"verified_reuse_reference",
                        "older_model_thought_omitted":thought is None and bool(step.thought)})
    return projected,changes


def aggregate_reuse_view(history,reuse_refs):
    """Collapse only verified no-evidence reuse entries in the prompt view.

    The latest thought and one reference per original receipt remain. All
    original step identities, actions and thoughts remain in the trace.
    No observed, failed, conflicting or unverified entry is aggregated.
    """
    by_step={r["step"]:r["source_step"] for r in reuse_refs}
    groups={}
    for step in history:
        if step.step_id in by_step:
            groups.setdefault(by_step[step.step_id],[]).append(step)
    omitted=set()
    last={}
    for ref,steps in groups.items():
        if len(steps)<2:
            continue
        latest=steps[-1]
        omitted.update(s.step_id for s in steps[:-1])
        last[latest.step_id]=replace(latest,observation=(
            f"{len(steps)} verified no-op reads referenced the same unchanged "
            f"receipt (first reuse Step {steps[0].step_id}, last reuse Step {latest.step_id}; "
            "intervening other actions are not counted). "
            +latest.observation+" Complete individual reuse records are archived."))
    return [last.get(s.step_id,s) for s in history if s.step_id not in omitted]


def project_identical_thoughts(history):
    """Replace only exact same-request reasoning text with a visible reference.

    Do not merge different interpretations or remove tool evidence. Keep
    the first full thought in the current rendered history, never refer to
    a previously sent request or to an omitted step. The reference is a
    view-only annotation; all original thoughts remain in the trace.
    """
    first={}
    projected=[]
    changes=[]
    for step in history:
        thought=step.thought
        if step.error or not isinstance(thought,str) or not thought:
            projected.append(step)
            continue
        original=first.setdefault(thought,step.step_id)
        pointer=f"Identical reasoning text to Step {original}; see that earlier thought."
        if original==step.step_id or len(pointer)>=len(thought):
            projected.append(step)
            continue
        projected.append(replace(step,thought=pointer))
        changes.append({"step":step.step_id,"source_step":original,
                        "kind":"identical_thought_reference",
                        "sha256":sha256(thought.encode()).hexdigest(),
                        "removed_chars":len(thought)-len(pointer)})
    return projected,changes


def project_state(state,ledger=None,*,aggregate_reuses=False,compact_identical_thoughts=False):
    history,references=project_history(state.history)
    # Validate the source against the original history before projecting it.
    reuse_view,reuse_refs=project_reuse_history(state.history,ledger)
    if reuse_refs:
        replaced={s.step_id:s for s in reuse_view if s.action_type=="receipt_reference"}
        history=[replaced.get(s.step_id,s) for s in history]
    references+=reuse_refs
    if aggregate_reuses and reuse_refs:
        history=aggregate_reuse_view(history,reuse_refs)
    if compact_identical_thoughts:
        history,thought_refs=project_identical_thoughts(history)
        references+=thought_refs
    return (replace(state,history=history) if references else state),references
