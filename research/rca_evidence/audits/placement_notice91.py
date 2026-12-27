"""Offline scoped comparison. No draft, labels, budget, future steps or scoring."""
import json
from cdea_conditional import comparison, compact
from discriminate90 import evaluate_gap, feedback, scope

MARK = "\n\n## Placement evidence comparison\n"
LIMIT = ("The initiating change is unknown. No sole cause or exclusion follows. "
         "Keep other supported explanations open.")


def notice(ledger, history, existing, sent, mode):
    """Recompute IDs after internal steps. Defer to active advice. Only a new receipt can trigger."""
    if sent or existing or not history or history[-1].action_type != "tool":
        return ""
    report, _ = evaluate_gap(ledger)
    if not report:
        return ""
    refs = report["refs"]
    if not refs or refs != sorted(set(refs)) or refs[-1] != history[-1].step_id:
        return ""
    valid = {e["step"]: e for e in ledger.entries if e["status"] == "observed" and not e["error"]}
    steps = {s.step_id: s for s in history if s.action_type == "tool"}
    for ref in refs:
        step, entry = steps.get(ref), valid.get(ref)
        if (not step or not entry or step.error or not step.observation
                or step.action_name != entry["tool"] or step.action_input != entry["args"]
                or step.observation != ledger.raw(ref)):
            return ""
    s = scope(ledger)
    if not s or s["p"][0] not in refs:
        return ""
    evidence = comparison(report, len(s["nodes"]))
    if not evidence:
        return ""
    if mode == "conditional":
        msg = dict(refs=refs, pending_pod_step=s["p"][0], **evidence, limit=LIMIT)
    elif mode == "compact":
        msg = compact(report, len(s["nodes"]), s["p"][0])
        if not msg:
            return ""
    elif mode == "projection":
        msg = feedback(report)
    else:
        raise ValueError(mode)
    return MARK + json.dumps(msg, sort_keys=True, separators=(",", ":"))
