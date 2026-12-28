# Main Agent-level factorial experiment (development round 8)

The main research question is improvement over the unchanged Cloud-OpsBench skill Agent, not improvement over Direct Fill. The previous semantic-factorial matrix remains a supplementary internal ablation.

| Arm | CDEA acquisition | ASRS stop control |
|---|---|---|
| native_baseline | off | off |
| native_cdea | on | off |
| native_asrs | off | on |
| native_cdea_asrs | on | on |

## Isolation contract (implementation acceptance required)

All four arms must use the same native diagnostic harness, system prompt, symptom graph, case query, registered tools and output parser. The baseline must execute the repository's actual `agents/cloudops_skill_agent/run.py:run_case` with default HarnessHooks, no research Advisor, progress recovery, automatic gap reads, semantic requests or acceptance gate. An external request journal and matched configuration/transport limits are permitted. No original source/data/evaluator edits.

CDEA-only: use the actual research acquisition policy; native valid Submit must remain sufficient. Do not run numbered or semantic stopping review. ASRS-only: no CDEA Advisor, automatic gap acquisition, Direct Fill policy or CDEA recovery guidance. ASRS can evaluate the evidence obtained by the native diagnostic loop, request bounded semantic/numbered review, and hold an insufficient draft. It must not silently execute a CDEA-selected read. Combined: both modules enabled. A held draft may cause normal model-directed investigation. ASRS may express unresolved obligations without selecting tool actions in the ASRS-only arm.

The existing archived research dispatcher is not automatically equivalent to the original Agent. Before paid execution, demonstrate identical baseline prompt/trace behavior against the native entry, test all four modes on the same scripted actions, explicitly test disabling the Advisor and automatic reads, and verify no experimental semantic acceptance in the disabled arms. Source parity, budget/accounting and output provenance must be checked. Do not relabel `direct_autonomous` or `direct_semantic_assisted` as the native baseline or ASRS-only arm.

## Matched configuration (proposed, not yet authorized for paid execution)

- Qwen 3.8 Flash, temperature 0.6, same endpoint, thinking disabled, zero SDK automatic retries, 60s timeout.
- 200 maximum model requests and 200 maximum tool calls per arm. The equal ceilings allow the native Agent's 200 diagnostic steps without an additional research-only tool restriction; for treatment arms every review and automatic read must be charged. Diagnostic generation cap 550 tokens; ASRS review cap 2048, with no review when ASRS is disabled.
- Same explicit cases per arm; seeded case and arm ordering; separate development versus confirmatory cases. The previous 8-case cohort can be used for offline/initial development checks, not final confirmatory claims.
- Freeze exact source fingerprints and case fingerprints before any live run. Retain private traces, model journals and outcome counts. Public repository must never receive plaintext private traces.

Primary official metrics: JRA, CA and FA, including all planned denominators, missing runs and abstention. Secondary: correct/wrong acceptance, correct terminal draft rejection (ASRS arms), charged tools/model calls, input/output tokens, latency. Factorial contrasts: baseline→CDEA, baseline→ASRS, baseline→combined, CDEA→combined, ASRS→combined, and interaction (combined − CDEA − ASRS + baseline). Include paired per-case differences and uncertainty; this development pilot does not establish generalization. Compare native trace files with the unchanged official evaluator.

## Current implementation status

Native baseline, independent CDEA/ASRS treatments, four-arm native execution, official scoring and encrypted trace roundtrip passed offline at revision `29ac257a4a5e4351e070a07b79362ef38859d68b`. The latest prompt-receipt integrity and provider-failure checks require fresh offline validation. The existing semantic-factorial remains supplementary only.

Round 8 uses the explicit `graded_pilot_cohort.json` development cohort, seed 20261208, four matched arms, 32 planned runs and aggregate ceilings of 6,400 model requests and 6,400 tools. All model prompts and responses are retained only in private encrypted traces. A live launch requires a newly added explicit authorization marker matching the frozen code revision and regenerated plan ID, plus verified independent archive credentials. Incomplete matrices must not be reported as completed experiments. No paid experiment is triggered by this protocol.


## Research objective clarification (post-round-8 development)

The two co-primary objectives are correct root-cause localization and sufficient evidence supporting the diagnosis under the benchmark observation boundary. Token, tool and model-call counts and time are secondary efficiency outcomes, not mandatory reductions and not reasons to discard material evidence. CDEA prioritizes independently admissible evidence tests and discriminative value; efficiency can break equivalent-quality ties. ASRS decides whether the evidence warrants a diagnosis, requires continued inquiry, or leaves unresolved uncertainty. It is not an unconditional early-stop or token-minimization policy. A correct diagnosis may legitimately require additional evidence.

Evaluate JRA/CA/FA with the untouched official scorer. Separately evaluate the same four arms with `runtime/offline/native_independent_evidence.py`. Prepare randomized private review packets from actual native trace tool results (baseline) and verified native plus automatic receipts (treatments). Hide policy, acceptance, internal ASRS verdicts, scoring labels and model rationale. Do not assume full blinding when evidence content reveals a strategy. Remove only exact duplicate receipts; retain conflicts, missing/error observations and scope. Reviewers apply a frozen independent rubric for object binding (B), positive mechanism (M), observed linkage (L), and local material-alternative discrimination (D), not global exclusion X. Each judgment requires its own evidence references and explanation; explicitly record limits. Do not equate the runtime gate with evidence sufficiency. Prefer independent reviewers with separately recorded ratings and prespecified adjudication; reviewer identities and review data stay private. Before confirmatory experiments, freeze the rubric, report inter-reviewer agreement and define adjudication. Automated structural checks alone do not establish evidence sufficiency.

Report all-planned correct-and-evidence-qualified accepted diagnoses and evidence-qualified accepted diagnoses, as well as condition-specific ratings, unaccepted draft ratings and review coverage. Incomplete reviews and missing runs must be exposed with bounds, not silently classified as insufficient. A high conditional accuracy among accepted cases is not sufficient when correct drafts are rejected. Retain primary official accuracy separately; independent evidence review is a new supplementary/co-primary endpoint, not a change to historical official scores. Never use blinded review or test labels to tune on confirmatory cases. Repeated development cohorts are for failure analysis only; use untouched cases for confirmatory evaluation.

Development receipt reuse and prompt deduplication are retained as non-evidence-destroying safeguards. The current fixed consecutive-reuse termination threshold requires separate sensitivity and correctness-preservation assessment; it is not a research objective. No new paid experiment is authorized by this clarification.
