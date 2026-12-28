"""Offline paired intervention. Never alter the native agent or default CDEA policy."""
from collections import Counter
from hashlib import sha256
from contextlib import contextmanager
from types import SimpleNamespace
from unittest.mock import patch

from archive_review_pairs import read
import cdea_prompt_context as context

# Generate the static introduction with no links. Only rewrite renderer-owned
# prefixes, never search observations, the full prompt, or JSON for instructions.
LEGACY = context.comparison_context(
    SimpleNamespace(entries=[dict(step=1, status="observed")]), [], compact=False)
BRIEF = (
    "\n\n## CDEA mechanism-oriented evidence use\n"
    "Separate effect from mechanism. In the same incident, compare original facts "
    "distinguishing plausible causes. Shared symptoms or identities cannot distinguish them. "
    "Note contrary and unavailable evidence. Tests and reads do not prove outcomes. "
    "Missing evidence is not refutation. Reuse unchanged receipts. "
    "Follow the original protocol. CDEA neither accepts nor stops."
)
SHARED = (
    "\n\n## CDEA evidence comparison guidance\n"
    "Indexes, read bases and questions are partial leads, without ranking, verdict or acceptance rules. "
    "Inspect original receipts here. Reuse unchanged data. Separate binding, mechanism and symptom linkage. "
    "Compare independently grounded alternatives in the same incident on equal evidence, using "
    "distinguishing facts, not counts, shared symptoms, prominent metrics or caller location. "
    "Check operations and execution conditions against observed effects. Loops, sleep and I/O alone "
    "are ordinary. OOM is nonspecific. Config cannot establish usage, aggregates cannot localize, "
    "logs and topology cannot establish aligned execution. Traffic decline and TCP retransmits "
    "cannot measure loss, retransmits cannot measure delay, service latency cannot measure RTT. "
    "Connectivity, health, topology and timeouts cannot replace direct measurements. "
    "A baseline/current row cannot date onset, change or recovery. Alert timezone unspecified. "
    "Missing, conflicting, withheld, omitted or unverified data cannot refute. "
    "no_validated_acquisition_path limits this planner only. Preserve uncertainty. "
    "Follow the original protocol. CDEA neither accepts nor stops."
)


def shorten(block):
    for label, original, brief in (("shared", context.GUIDANCE, SHARED),
                                    ("mechanism", LEGACY, BRIEF)):
        if original and block.startswith(original):
            assert len(brief.encode()) < len(original.encode())
            return label, brief + block[len(original):]
    return "unchanged", block


@contextmanager
def brief_renderer():
    render = context.render_cdea_context
    edits = []

    def variant(ledger, acquisition, *, compact=True):
        # Complete the original layout selection first, including the recursive
        # legacy render. Do not change the choice of view or its data.
        block = render(ledger, acquisition, compact=compact)
        if not compact:
            return block
        label, short = shorten(block)
        edits.append((label, block, short))
        return short

    with patch.object(context, "render_cdea_context", variant):
        yield edits


def compare_requests(before, after, edits):
    counts = Counter(traces=1, changed_traces=int(before != after))
    for a, b, (label, old, new) in zip(before, after, edits, strict=True):
        if old:
            assert a.count(old) == 1
        counts["comparison_bytes"] += len(old.encode())
        if old != new:
            start = a.index(old)
            assert b == a[:start] + new + a[start + len(old):]
        else:
            assert a == b
        delta = len(a.encode()) - len(b.encode())
        counts.update(requests=1, original_bytes=len(a.encode()), brief_bytes=len(b.encode()),
                      saved_bytes=delta, changed_requests=int(a != b))
        counts[label] += 1
        counts[label + "_saved"] += delta
    return counts


def paired(run, case, actions, reference, destination, before):
    with brief_renderer() as edits:
        after, *_ = run(case, actions, destination, True)
    counts = compare_requests(before, after, edits)
    for filename in ("ledger", "observations", "advice", "reviews", "result", "trace"):
        left, right = [read(path / (filename + ".json")) for path in (reference, destination)]
        if filename == "result":
            for result, sent in ((left, before), (right, after)):
                frames = result["online_evidence"]["semantic_shadow"]["frames"]
                for frame, prompt in zip(frames, sent, strict=True):
                    assert frame["prompt_sha256"] == sha256(prompt.encode()).hexdigest()
                    del frame["prompt_sha256"]
        if filename == "trace":
            for trace, sent in ((left, before), (right, after)):
                for step, prompt in zip(trace["steps"], sent, strict=True):
                    assert step["prompt"] == prompt
                    del step["prompt"]
                    for key in ("model_latency", "tool_latency"):
                        step.pop(key, None)
        assert left == right, filename
    return counts
