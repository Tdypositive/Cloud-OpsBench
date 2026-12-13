"""Prompt-only CDEA rendering with shared guidance and unchanged data.

The diagnostic call is stateless. Every raw native/automatic observation
remains available in the same prompt, with its original receipt identity.
Only repeated *instruction prose* is consolidated; no source, log, alert,
scope, counter-evidence, ambiguity or unavailable-state data is summarized
or removed by this module. Existing legacy renderers are retained for
offline comparison. No model/tool execution, ranking or stopping here.
"""
from native_semantic_acquisition import evidence_index_prompt
from cdea_comparison_inputs import comparison_inputs_prompt
from cdea_mechanism_context import comparison_context

GUIDANCE=(
    "\n\n## CDEA evidence comparison guidance\n"
    "The following indexes, read bases and questions describe observed inputs and acquisition opportunities, "
    "not ranked causes, exhaustive alternatives, test outcomes or acceptance criteria. "
    "Inspect full referenced receipts in this prompt; avoid rereading unchanged data. "
    "Separate object binding, local mechanism and symptom linkage; compare competing explanations "
    "within the same incident scope using facts that would differ between them, not counts of receipts or shared symptoms. "
    "Inspect actual operations and execution conditions against the observed effect dimension; "
    "ordinary loops, sleep or I/O are not defects by themselves, and OOM is nonspecific. "
    "Configuration is not runtime usage; aggregate effects are not per-object attribution; "
    "logs and static topology are not aligned execution paths. Traffic rate decline and TCP retransmission "
    "are not measured packet-loss rates, TCP retransmission is not direct network delay, "
    "and service latency is not network RTT. A same-row baseline/current comparison does not establish incident "
    "onset, a configuration change or recovery; the alert window timezone is unspecified. "
    "Compare locations and mechanisms on equal observation bases; "
    "neither metric prominence nor caller placement establishes origin. "
    "Missing, conflicting, withheld, omitted or unverified inputs do not refute a hypothesis; "
    "a no_validated_acquisition_path entry limits this planner, not the environment. "
    "Do not substitute connectivity, healthy components, topology or timeouts for absent direct measurements. "
    "Preserve uncertainty, investigate independently grounded contrasts when possible, and follow the original output protocol. "
    "CDEA makes no acceptance or stopping decision."
)


def render_cdea_context(ledger,acquisition,*,compact=True):
    """Both modes consume exactly the same observation-derived views."""
    blocks=(evidence_index_prompt(ledger,compact=compact),
            comparison_inputs_prompt(ledger,compact=compact),
            comparison_context(ledger,acquisition.records,compact=compact),
            acquisition.local_evidence_context(compact=compact))
    placement=getattr(acquisition,"placement_comparison_context",None)
    if placement is not None:
        blocks+=placement(),
    result="".join(blocks)
    # The original guidance was present for any successful observed receipt,
    # even if its pointer list was empty. Retain shared instructions then too.
    observed=any(e["status"]=="observed" and not e.get("error") for e in ledger.entries)
    if not compact or not (observed or result):
        return result
    candidate=GUIDANCE+result
    # On sparse evidence states the original single short instruction may
    # be smaller. Select the shorter UTF-8 rendering on the same state;
    # this is a character/byte optimization, not a provider token estimate.
    original=render_cdea_context(ledger,acquisition,compact=False)
    return candidate if len(candidate.encode())<len(original.encode()) else original
