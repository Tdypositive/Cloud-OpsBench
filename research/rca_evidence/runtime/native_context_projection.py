"""Lossless receipt-reference projection for the native CDEA prompt history.

Only exact, successfully observed same-request/same-content copies can be
replaced by a reference to the first full observation in the SAME prompt.
No distinct observation, conflicting receipt, unsuccessful response, action,
thought, ASRS event, or original trace is deleted. The evidence ledger and
native CaseState are never mutated. This is not semantic summarization.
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


def project_state(state):
    history,references=project_history(state.history)
    return (replace(state,history=history) if references else state),references
