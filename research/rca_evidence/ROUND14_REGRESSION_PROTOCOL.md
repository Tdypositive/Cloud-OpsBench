# Round 14: frozen CDEA discriminative-evidence regression

## Design and scope

This is a paired development regression, not a held-out or confirmatory
test. Repeat the exact three round-13 cases, with all four arms (12
diagnoses). Do not select cases on the basis of round-14 outputs.
The same original native Agent, benchmark, official evaluator and ASRS
stopping implementation are retained. CDEA is the only research
intervention changed from round 13.

Primary progressive contrasts: native_cdea minus native_baseline;
native_cdea_asrs minus native_cdea. ASRS-only is the factorial ablation.
Co-primary outcomes remain official joint root-cause accuracy and
independent blinded evidence qualification under the existing analysis
contract. Report all planned denominators and acceptance outcomes.
Cost and elapsed time are secondary outcomes. No claims of statistical
generalization from these three exposed development cases.

Qwen 3.8 Flash, temperature 0.6, seed 20261209, diagnostic/review generation
caps 2048 each, maximum 200 tool calls and 200 total model calls per
diagnosis. No automatic provider retries. The maximum model-request
ceiling is 2400 across the 12 diagnoses, not an expected cost. Preserve
identical settings, scoring and baseline comparisons with round 13;
identical settings do not guarantee identical stochastic responses.

## Frozen tested code

Runtime baseline: 93463ee08aedef2bf90096b7522e2a4f738b44dd.
Round-13 frozen reference: c5fd7e93b89b493b8328535d45bf871266323368.
Latest offline regression: 693/693 (run 48481613774).
Original-prefix compatibility: 375/375, 36 trajectories across 12
distinct cases (runs 48481669326 and 48481669324). These are historical
prefixes, not independent new diagnoses. The prior broad replay found
no new proactive opportunity in rounds 9 and 10; the latest replay
found two scope-bound post-source configuration opportunities in round
13. No measured live diagnostic gain has yet been established.

Require original Agent, benchmark, process labels and all other runtime
files to match the declared round-13 reference apart from the explicit
CDEA allowlist. Require actual four-arm scripted runtime and archive
integration and the full unit suite before the live gate. Freeze the
plan and analysis contract for the exact launch parent commit.

## Diagnostics and protections

Report typed resource comparison goals, proactive arbitration, ordinary
and recovery decisions, completed-source complementary acquisition,
actual observed versus unavailable return, source/receipt identities,
cross-channel input visibility, repeated/no-progress actions, ASRS
review/hold/redraft outcomes, and charged calls. Keep raw prompt/response
and tool observations encrypted and retain unchanged official metrics,
supplementary full-receipt metrics, and separate encrypted blind-review
mapping. Independent human evidence ratings are still required.

No paid run is enabled by this protocol or offline preflight. A subsequent
sole-addition round-14 authorization marker must bind the exact frozen
parent, plan ID, analysis ID, 12 runs and encrypted archive requirement.
Do not automatically retry a live job. An incomplete matrix is a failure
with partial encrypted records preserved. No case-specific rules,
benchmark-answer access during diagnosis or retrospective score changes.
