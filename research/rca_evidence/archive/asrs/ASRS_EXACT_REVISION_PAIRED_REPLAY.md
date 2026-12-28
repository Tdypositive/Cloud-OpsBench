# ASRS exact-revision paired replay and supplementary draft evaluation

## Verified exact revisions
Baseline 8d8484f09499220cf59487aba0fef06854c166a2 (fourth live pilot) and refactored 2d974a04407dacc31331aec1007a6031b6923f28. Git compare shows no changes to official Agent, Benchmark, official evaluator or CDEA selector. Workflow 48057969694, job 147448312270 completed successfully. Identical dependency specification, separate checkouts/processes, identical scripted initial actions/drafts/review rules, native tool observations, metadata canary. No paid requests. All 12 pairs share identical initial observation/draft digest; shared-prefix B/M/L/X values agree. 10 pairs share complete prefix sequence. The remaining 2 are the same exposed service scenario under two acquisition strategies, not independent cases.

|Fixture (each direct_fill and cdea)|Old|New|Tools old/new|Models old/new|
|---|---|---|---|---|
|stable_route|accept|accept|4/4|6/6|
|unreachable_lead|abstain|accept|3/4|4/6|
|no_read_budget|abstain|abstain|3/3|4/4|
|qualified_alternative|accept|accept|4/4|7/7|
|provisional_quota|abstain|abstain|3/3|5/5|
|component|accept|accept|4/4|6/6|

Total accept 6/12 -> 8/12. For both unreachable-lead runs the new algorithm executes one additional valid read, fresh draft and one review. All other selected fixtures unchanged in outcome, costs and prefixes. This is a controlled mechanism test, not a JRA estimate, independent generalization, or a guarantee that every observed acceptance is the correct incident-level cause. This comparison evaluates combined refactoring, not every component separately. Fixture reviewers use deterministic expected observation patterns; no independent evidence sufficiency adjudication.

Artifact: https://github.com/Tdypositive/Cloud-OpsBench/actions/runs/48057969694/artifacts/16166591302 (sanitized report only, digest sha256:eed189db3b63447f68413a096364d2276ff61c6c19511130d682e504145faaca). Workflow logs provide the same counts.

## Supplementary terminal draft evaluation
asrs_draft_score.py (post-run scoring only) evaluates actual rank-one terminal draft with native prediction_scores and ground truth. Require native accept/abstain, matching last graded event, candidate and gate; exclude budget/other status, missing or mismatched records, and validator failures. No earlier-draft fallback. Report counts and label correctness only, not raw draft. Correct-draft rejection rate = abstain_correct/(accept_correct+abstain_correct), undefined for zero denominator. Rejected draft correctness = abstain_correct/(abstain_correct+abstain_incorrect), also undefined for zero denominator. Neither is evidence-sufficient over-rejection. Independent evidence adjudication remains necessary. Native scorer, trace, and official JRA unchanged. Existing provisional metrics retained. Tests and frozen score-pipeline assertion submitted at 447a774498c1e272891079af80a48642f54a1328; verify latest CI before new paid run.

## Remaining
Freeze next development pilot after CI; collect supplementary terminal draft scores and controller state. Use independent evidence reviewers for ORR, with fixed task scope and instructions, blinded policy/outcome where possible. Existing evidence review/export must be extended or verified for graded rejected drafts, not assume all exported packets are eligible. No calibration threshold; no paid model requests in this stage. Historical fourth-pilot raw traces not retained; cannot retrospectively measure correct rejected drafts from redacted audit.
