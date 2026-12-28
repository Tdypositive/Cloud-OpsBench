"""Decision-focused CDEA guidance when an observed comparison stalls.

Reuse the existing question clock and admitted acquisition frontier.
No new tool, LLM call, candidate verdict, action ban or stopping control.
The prompt's ordinary action protocol stays intact.
"""
from native_progress import NO_PROGRESS_INTERVAL

POLICY="focused_progress_v1"
STALL_MARKER="\n\n## CDEA unresolved comparison progress\n"
FRONTIER_MARKER="\n\n## CDEA current investigation options\n"
MARKER="\n\n## CDEA next-action comparison checkpoint\n"
INSTRUCTION=(
    "Before selecting the next action, use the existing Thought field to state briefly: "
    "which unresolved comparison matters, which actual observation supports investigating it, "
    "and what different possible result of the proposed action would change that comparison. "
    "Consult the current investigation options above. If the relevant discriminator has no validated "
    "acquisition path, keep that limitation explicit; do not replace it with an unrelated new observation. "
    "Explore an alternative mechanism only on its own observed basis. A new source file, log or "
    "inventory is useful only when it addresses a concrete remaining question; novelty alone is "
    "not diagnostic progress. Other registered native investigations remain available when justified. "
    "For Submit, explain why existing evidence warrants the proposed diagnosis and preserve unresolved "
    "alternatives; this checkpoint neither requires nor prohibits submission. "
    "Do not add new output fields or another action."
)


def render(stall_guidance, acquisition, *, frontier_already_visible=False):
    """Add actionable guidance only when the existing independent clock stalls."""
    if type(frontier_already_visible) is not bool:
        raise ValueError("Expected boolean frontier visibility")
    if not stall_guidance:
        return ""
    if not stall_guidance.startswith(STALL_MARKER):
        raise ValueError("Expected existing comparison-stall guidance")
    frontier="" if frontier_already_visible else acquisition.recovery_frontier()
    if not frontier_already_visible and not frontier.startswith(FRONTIER_MARKER):
        raise ValueError("Missing current admitted CDEA frontier")
    return frontier+MARKER+INSTRUCTION


def verify_delivery(trace,journal,events,enabled,*,allow_missing=False):
    """Check actual charged prompt delivery and isolation, not LLM compliance."""
    if type(enabled) is not bool:
        raise ValueError("Expected boolean focused CDEA option")
    numbered={a["model_call"] for e in events for a in e.get("review_attempts",[])
              if type(a.get("model_call")) is int}
    diagnostic=[r for r in journal if r["round"] not in numbered
                and r.get("request_kind")!="performance_semantic_shadow"]
    if enabled and len(diagnostic)!=len(trace["steps"]):
        raise ValueError("Focused CDEA diagnostic journal mismatch")
    if not enabled:
        # Old experiments may have no captured prompts in synthetic fixtures.
        # No claim about raw text inside observations is made here.
        return
    for step,request in zip(trace["steps"],diagnostic,strict=True):
        prompt=request.get("prompt")
        if prompt is None and allow_missing:
            prompt=step.get("prompt")
        if not isinstance(prompt,str) or prompt!=step.get("prompt"):
            raise ValueError("Focused CDEA prompt differs from native trace")
        stalled=STALL_MARKER in prompt
        if prompt.count(MARKER)!=int(stalled):
            raise ValueError("Focused CDEA checkpoint delivery differs from stall signal")
        if stalled and (FRONTIER_MARKER not in prompt or MARKER+INSTRUCTION not in prompt):
            raise ValueError("Focused CDEA current options or instruction missing")
