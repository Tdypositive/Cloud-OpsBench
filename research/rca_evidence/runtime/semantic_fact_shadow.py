"""Capture model-visible receipts before execution; inspect native responses in shadow.

No prompt edits, no additional model calls, no admission into verified F/Q/V.
"""
from copy import deepcopy
from evidence_span_handles import menu_line
from hashlib import sha256
from semantic_fact_proposals import MARKER, evaluate_thought, candidate_view, parse_protocol
from semantic_fact_state import PROMPT_MARKER


def visible_receipts(ledger, projected_history, automatic):
    """Use exact raw receipt in the rendered view, not all accumulated receipts.

    Compact duplicate pointers are deliberately not citation sources. The
    corresponding full original remains eligible. Automatic negative refs
    must be explicitly included in this request's serialized packet.
    """
    rendered = {}
    for s in projected_history:
        if s.action_type == "tool" and not s.error:
            rendered[s.step_id] = (s.action_name, s.action_input, s.observation)
    for row in automatic:
        if type(row["ref"]) is int and row["ref"] < 0:
            rendered[row["ref"]] = (row["tool"], row["arguments"], row["observation"])
    visible = {}
    for e in ledger.entries:
        ref = e["step"]
        if e["status"] != "observed" or e.get("error") or ref not in rendered:
            continue
        tool,args,raw = rendered[ref]
        if (tool == e["tool"] and args == e["args"] and isinstance(raw,str)
                and raw == ledger.raw(ref)
                and sha256(raw.encode()).hexdigest() == e["observation_sha256"]):
            visible[ref] = (deepcopy(e), raw)
    return visible


class SemanticShadow:
    def __init__(self, parser):
        self.parser = parser
        self.pending = None
        self.frames = []

    def capture(self, step_id, prompt, ledger, projected_history, automatic, *, spans=None):
        if self.pending is not None:
            raise ValueError("Unconsumed semantic shadow request")
        if spans and (PROMPT_MARKER not in prompt or menu_line(spans) not in prompt.splitlines()):
            raise ValueError("Evidence span menu was not delivered")
        self.pending = (step_id, prompt, visible_receipts(ledger, projected_history, automatic),deepcopy(spans))

    def consume(self, step):
        if self.pending is None:
            raise ValueError("Missing semantic shadow request")
        step_id, prompt, visible, spans = self.pending
        self.pending = None
        if step.step_id != step_id or step.prompt != prompt:
            raise ValueError("Semantic shadow request mismatch")
        parsed = self.parser.parse(step.raw_model_output or "")
        thought = parsed.get("thought") if parsed.get("type") == "tool" else None
        recovered = "semantic_tail" in parsed
        if recovered:
            thought=parsed["semantic_tail"]
        marker = isinstance(thought,str) and any(line.startswith(MARKER) for line in thought.splitlines())
        result = evaluate_thought(thought, visible, spans)
        protocol,_ = parse_protocol(thought)
        if parsed.get("type") != "tool":
            protocol = "native_unparsed"
        self.frames.append(dict(step=step_id, prompt_sha256=sha256(prompt.encode()).hexdigest(),
            visible_refs=sorted(visible), offered_evidence_spans=len(spans or {}), parsed=parsed.get("type")=="tool",
            proposal_block_present=marker, protocol_status=protocol,
            protocol_requested=PROMPT_MARKER in prompt, terminal_sidecar_recovered=recovered, **result))
        return self.frames[-1]

    def export(self):
        if self.pending is not None:
            raise ValueError("Unconsumed final semantic shadow request")
        proposals=[p for f in self.frames for p in f["proposals"]]
        return dict(policy="semantic_proposal_shadow_v1",frames=self.frames,
                    candidates=candidate_view(proposals),decision_authority=False)
