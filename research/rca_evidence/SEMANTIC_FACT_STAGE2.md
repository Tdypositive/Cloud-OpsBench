# Stage 2: Semantic fact admission (offline prototype)

This stage adds a source-bound proposal contract, not a new stopping policy.
The existing seven-tuple and live runtime remain unchanged until the actual
native delivery, history-prefix replay and structured output compatibility
tests pass. No extra model calls are needed by the prototype.

- S04/S12: optional one-line JSON within parsed Thought, containing object,
  mechanism, interpretation, condition, direction and exact quote citations.
  A citation must bind uniquely to an observed receipt that was visible before
  the model produced the proposal; hash and offsets are recorded.
- H02/H03: candidate and claimed evidence edges remain tentative. Duplicate
  content cannot be treated as independent evidence.
- S07/H08: four-valued combination is limited to independently validated active
  evidence; citation matching alone does not establish semantic entailment.
  A cited source configuration does not by itself establish actual execution,
  incident causality, or exclusion of competitors.

Next gate: verify the actual native parser and prompt-prefix boundary, capture
explicit proposals without changing native Action/Action Input, then replay
actual historical model responses separately from structured fixtures. Historic
free-text responses without structured citations must not be counted as
rejected or fabricated evidence. Measure coverage, citation correctness, and
semantic correctness separately. Integrate into online state only after that
gate. Keep original agent, benchmark, scoring and ASRS unchanged.

## Native shadow delivery gate

Stateful CDEA now captures exact projected native and automatic receipt visibility before each diagnostic request. The unchanged native parser processes its response at the next context build (or after final termination). Results are saved under online_evidence.semantic_shadow only. No prompt changes, decision authority, or extra provider calls. Historical archived free text is measured separately, not retrofitted with citations. CI exercises the native parser, actual CDEA/combined harness and restores rounds 21–22 with archive hashes checked. Active semantic prompting and F/Q/V admission remain future work.

## Active extraction and tentative state

The stateful CDEA path now appends an optional evidence-proposal instruction only when the actual projected request contains observed receipts. The first model request, Action and Action Input are unchanged. No extra model call is introduced. A new semantic subview of the existing state records verified literal citation spans (F_citations), tentative candidates (H_proposed, with claimed edges and unknown verdicts), and quarantined interpretations when the same request has incompatible observations. This subview is not a new mathematical state component and is not consumed by the current stopping or acquisition planner. The independently verified F/H/Q/V and official scoring are unchanged. No semantic interpretation is promoted by a quote match alone. Further semantic entailment validation and decision integration remain pending.

## Independent candidate checks

Exact model-proposed public object/cause pairs are mapped against the unchanged native contract. Existing observable snapshot validators independently recompute B/M/L/X from actual receipts. Mapped candidates enter the existing H/Q/V/G views, with findings and references from validators only; unmapped interpretations remain tentative. Agreement with a model edge is not semantic entailment of the cited text. New model-side candidate deltas are logged separately from receipt-side changes. Quarantined proposals are removed unless independently observed. The acquisition planner and stopping hook still use their existing inputs; no new stopping criterion, planner authority, or extra model calls. Code-defect M/L/X still lack general native semantic verification.

## Candidate-specific advisory fallback

The ordinary automatic acquisition plan remains unchanged. When there is no material ordinary option or conditional path, the material frontier may expose a mapped, citation-bound semantic candidate's independently admitted local B/M/L checks. Only complete validator-declared groups within budget are exposed; no discovery, model-supplied tool arguments or extra automatic reads. Candidates with refuted/conflicted local conditions or only claimed refutation are not used. The frontier cache includes semantic candidate identity and current independent verdicts, so a model update can refresh options without a new receipt. State feedback reports changed mapped verdicts only, bounded to four rows. These checks do not prove model interpretation or authorize stopping. Real model adoption and diagnosis improvement remain unmeasured.

## Receipt-bound diagnostic effect

Each stateful tool receipt now records its immediate independent finding transitions, newly cited positive/negative findings, conflicts, lost findings and local comparison changes. Receipt attribution requires a fresh observed return whose reference occurs in the new finding; indirect reevaluation remains separate. Only two candidates with the same nonempty validated scope and supported B are compared; opposite independently supported/refuted M or L findings form a local contrast, not exclusivity. Automatic CDEA records bind actual receipt effects and declared condition-type matches (not necessarily intended candidate resolution). A bounded prompt summary reports receipt-bound key changes. No ranking or stopping policy is changed in this gate. Future work must measure delayed model-mediated effects separately and use actual feedback to improve action selection without mistaking untracked effects for useless reads.

## One-turn adaptive intervention

Only stateful CDEA uses the new yield decision. If the latest actual native receipt directly changes an independently bound local M/L verdict, with the finding still present and no conflicting or lost findings in the effect, the optional pre-request automatic chain and recovery are skipped for one request. Existing evidence and native actions remain available. No persistent penalty for unknown, untracked or coverage-only effects; ordinary planning resumes on the next decision. Each intervention records charged tool counts before and after. Delayed use of earlier reads is tracked through valid model proposal citations, separately from immediate receipt effects; this is not semantic correctness, adoption causality or final diagnosis benefit. Existing nominal ranking is unchanged and ASRS hooks remain unchanged. Further real model validation is required.

## Candidate-specific action value and fixed-prefix audit

Validator groups retain exact candidate-condition obligations alongside the existing deduplicated nominal goals. A stateful-only tie-break may prefer a complete current local M/L test for an independently bound candidate (especially its last unknown local condition), only among equal quality, joint and completion-distance ranks, with no changed contrast priority or continuing source/question batch. No model claim, success probability, candidate-count reward or historic tool penalty. Actual receipt feedback separately records exact candidate-condition matches, not just condition type. Fixed-prefix historical replay audits receipt effects and immediate native yield eligibility; it cannot infer changed actions, responses or diagnosis outcomes. Real model validation is still required.

## Candidate value compatibility correction

The first full regression on 0ca8e76 reported seven errors in older generic check/candidate interfaces (missing optional candidate_groups or identity). Preserve the legacy interface without fabricating identities: only a nonempty actual candidate identity creates an exact obligation; older checks retain the original group filter. Historical fixed-prefix replay independently completed 157 receipts (82 native, 75 automatic), with zero directly attributed M/L/X transitions and zero strict one-turn yield prefixes. The historical responses lacked the new extraction protocol. These counts are not evidence that model reasoning failed or that actual automatic reads were ineffective. The current strict yield trigger is not empirically supported by this sample; do not broaden evidence verdicts to improve the trigger count.

## Layered intervention (development policy)

Historical strict native yield eligibility was zero in 157 receipts. Preserve the independent four-valued verdicts and strict gate, but admit a single-turn courtesy when a fresh native receipt directly changes a still-current B finding or tracked comparison input, or the same response supplies a previously unseen, active, mapped, noncontradictory M/L interpretation with independently supported B. Repeated paraphrases, unsupported object binding, invalidated edges, source-coverage-only changes, unavailable receipts and conflicting/lost findings do not establish soft progress. Never allow consecutive soft yields; the next request re-evaluates ordinary planning unless independently verified key progress warrants strict yield. The semantic tier is only a scheduling signal, not verification. Historical replay counts isolated observation eligibility without inferring counterfactual actions or semantic responses. No new model call, case-specific rule, acceptance relaxation or label access.

## Real model protocol correction

The frozen cb988da single-arm experiment delivered the semantic extraction prompt on 23 of 27 diagnostic requests. One structured proposal used a 145-character free-text condition rather than an enum; no proposal was admitted. The revised prompt explicitly requests one final Thought line, including an explicit empty array if no material interpretation exists, provides syntax-only placeholders, separates the explanation from the condition enum and preserves exact receipt citation checks. Omission or malformed proposals remain non-blocking for the original native action. Shadow audit distinguishes omitted, empty, malformed, duplicate and submitted blocks. No extra model request or retry. The previous real results are not retroactively reinterpreted as valid semantic proposals. Actual adherence must be measured in a future authorized development experiment. Posthoc official labels show that the remaining error is object localization, not the mechanism category; no labels enter the online prompt or runtime.

## Symmetric localization projection

The real run preserved two differently grounded location hypotheses but selected the prominent retransmission signal location, while the official posthoc label matched its mechanism but not its object. CA denotes component accuracy; FA denotes fault-type accuracy. For an existing network-scope comparison, the stateful prompt now renders each observed or placement-related location in an equal-shaped row: observed signal refs, affected-object and placement refs, independent candidate verdicts. Missing or conflicting placement is explicit; no new fault ranking, observation, action or stopping rule. The direct-discriminator capability limits remain visible, while the redundant static channel catalogue is omitted in this projection. Non-network questions and legacy CDEA stay unchanged. This is a first scope-comparison representation for the network question, not a validated general causal localization algorithm. Real benefit still needs measurement.

The first scope regression at 15e4db1 exposed two genuine missing-placement projection failures. Empty per-application placement arrays must remain unresolved even when their dictionary key exists. The fix preserves both assertions and avoids importing an unrelated TestCase into unittest discovery. No change to actual acquisition, verdicts or stopping.

## Round 24 forensic correction

All five invalid diagnostic actions in round 24 contained a single terminal JSON semantic sidecar, and their action prefixes passed the original parser. This does not establish that executing those actions would yield a correct diagnosis. The research-only adapter first delegates to the unchanged native parser and narrowly recovers only a previously rejected response containing one terminal JSON array with an otherwise valid single Thought/Action/Action Input prefix. It never rewrites action parameters or predictions, and native submission validation is preserved. The raw response remains recorded; the shadow separately records sidecar recovery and applies the existing exact receipt/quote checks. Optional semantic requests are now gated on new material visible receipts or completion of displayed source coverage. Unverified semantic claims remain auditable but do not by themselves suppress acquisition. In round 24 the same aggregate CPU alert supported different mechanisms, and semantic courtesy yields occurred without any new independent M/L/X verification. Explicit citations covered 6/15 automatic receipts; missing citations do not establish non-use. No case-specific rules or labels enter online behavior. Real effects remain to be validated.

## Candidate claim comparison

Round 24 showed the same alert repeatedly cited for distinct mechanisms, with two tentative semantic yields and no independent M/L/X progress. The revised comparison indexes active mapped support claims on a shared object or mechanism axis. Identical raw content is matched by its hash, overlapping literal spans distinguished from nonoverlapping spans of the same source, and separately cited sources remain explicitly unverified. Comparison rows do not assert exclusivity, probabilities, causal entailment, or permission to stop. Only bounded changed/withdrawn rows are projected, with delivery cursors retaining undispatched updates. This is a first comparison interface, not a proven discrimination policy. The native network audit now checks the new projection's actual placement receipt references instead of searching obsolete field names.

## Candidate-specific action planning

The previous post-selection tie-break is replaced in the stateful runtime by a native planner callback before final decision metadata are built. A bound shared-source candidate pair provides an advisory target only if a currently admitted complete validator M/L obligation addresses one of its unresolved local tests. Preserve explicit decision-test scores, nominal joint priority, local-link reachability, existing scoped contrast changes, and incomplete-search fallback. A targeted pair test may outrank ordinary coverage inside that protected feasible pool, but no probability, mutual exclusion or causal discrimination is inferred. No new tool, candidate verdict or stopping rule. Without an admitted pair test the previous equal-quality bound-gap preference is retained. Direct fill and legacy modes are unaffected. A real planner integration test exercises the actual selection and audit fields, not a synthetic decision dictionary. No claim that the difficult network case has a currently available direct discriminator.

## Fixed-prefix result and bounded direction reconsideration

Round 24 replay (32 receipts, 30 request prefixes) recovered all five malformed terminal sidecars. It found five shared-claim comparison prefixes, two bound pair prefixes, zero admitted pair-specific tests, and zero changes in ranking. These are nominal opportunities on recorded prefixes, not evidence that native tools can never distinguish the cases. Do not add further ranking weights. A small advisory checkpoint now detects a fresh native source read within an affected scope that the existing network comparison adapter classifies as context-only, when validated direct discriminator channels remain unavailable and placement context is exhausted or observed. It identifies the actual source and comparison receipt refs and requests explicit distinct effect/execution reasoning before promoting a new local explanation. A recognized independent local anchor, a validated measurement path, unavailable/repeated read, or unrelated scope suppresses the checkpoint. The rule neither prohibits source investigation nor declares that the raw observation is irrelevant. It applies to the currently modeled network comparison family, not all fault types. The original planner, tool execution, candidate verdicts and stopping are unchanged. Fixed-prefix replay measures only checkpoint opportunities, never revised diagnoses.
