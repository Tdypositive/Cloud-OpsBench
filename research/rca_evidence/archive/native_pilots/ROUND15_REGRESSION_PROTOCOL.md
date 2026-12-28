# Round 15: joint-context efficiency development regression

## Scope and design

Repeat the same three round-14 development cases in all four arms (12
diagnoses) with identical original native Agent, benchmark, process
labels, official evaluator, model settings and ASRS implementation.
Research one is original Agent + CDEA; research two adds ASRS to the
same CDEA. ASRS-only remains the ablation. This is a matched development
regression, not a held-out or confirmatory evaluation.

The only changed research implementation relative to round 14 is CDEA
prompt/decision coordination: expose currently admitted alternatives
after verified first reuse; include ready conditional dependency
options when ordinary material goals are absent; replace identical
reasoning text with a reference to its full earlier text in the same
rendered request. Do not delete raw observations, alter evidence status,
force a read, add model calls or modify stopping decisions.

Frozen runtime baseline: 71cf2db3499640b06c0438d2b6c74bb621bbb36b.
Round-14 original reference: 1e259aa9fbca32634f202b8917649415558587af.
Offline full regression: 698/698, run 48493915900.
Historical original diagnostics: 102/102 exact prompt reconstruction,
43/43 CDEA-containing prefixes. Five verified post-reuse states yielded
three distinct legal options: two returned new cross-channel inputs and
one unavailable return. Exact duplicate reasoning had potential net
37157 characters on one exposed trajectory, not a measured token
reduction. Require actual projection verification of all 43 prefixes
with all raw observations and actions preserved before the paid gate.

## Fixed experiment settings and analysis

Qwen 3.8 Flash, temperature 0.6, seed 20261209, generation caps 2048
for diagnosis and review, 200 tools and 200 total model requests per
diagnosis; maximum 2400 model requests across the 12 diagnoses.
No automatic paid retries. Preserve the existing analysis contract:
primary progressive contrasts CDEA minus baseline and CDEA+ASRS minus
CDEA. Co-primary endpoints are official JRA and independent blinded
evidence qualification; cost is secondary. Report all planned
denominators and correct-held, incorrect-held, accepted-correct and
accepted-incorrect outcomes. Do not substitute full-receipt coverage
for human evidence sufficiency ratings.

Secondary historical contrast with round 14: JRA, full-receipt ECR/MC/EOC,
model/tool calls, token use (input and output), exact repeated reuse,
diagnostic versus review requests, and context characters. Audit
first-reuse option visibility, actual adoption and returned evidence,
conditional option availability, repeated reasoning projection and
submission behavior. Do not claim a stochastic cross-round difference
is causally attributed to an individual mechanism. No case-specific
rules or retrospective scoring changes.

Require exact protected source and five-file runtime allowlist checks
against round 14; require successful full regression, actual scripted
four-arm integration, archive roundtrip, historical projection audit,
deterministic cohort, exact plan/analysis IDs and encrypted archive.
A later sole-addition round-15 authorization marker binds the precise
tested launch parent, both IDs, 12 diagnoses and encrypted trace
requirement. Preflight performs zero provider requests. Retain original
encrypted prompts/responses, tool results, scoring and blinded review
mapping. Incomplete matrices fail with partial encrypted archive
preserved. No paid run is authorized by this protocol.
