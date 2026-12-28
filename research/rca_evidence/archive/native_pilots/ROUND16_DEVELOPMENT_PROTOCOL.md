# Round 16 expanded native development evaluation (proposed, not authorized)

## Purpose and exposure boundary

Evaluate root-cause localization and observed-evidence sufficiency for the current generic CDEA and ASRS implementations. Sample twelve distinct Boutique Hard cases, stratified by codedefect and performance, using only tracked cache paths and seed 20261209. Exclude case references from tracked research and CI files and all assignments from recovered round 7–15 plans. Do not inspect labels or prior scores to choose cases. The sample is new relative to these known exposures, not certified held-out, skill-disjoint, representative of all Cloud-OpsBench categories, or confirmatory. Prior automated scans and early undocumented exposure remain limitations.

## Four-arm matrix

- Native Agent.
- Native Agent + CDEA (research contribution 1).
- Native Agent + ASRS (ablation).
- Native Agent + CDEA + ASRS (research contribution 2).

48 planned diagnoses, each case paired across all four arms. Randomize case/arm order deterministically; the seed is not an API sampling seed. Qwen3.8-flash, temperature 0, omit enable_thinking, 4096 diagnostic and review output limits, 200 model and 200 charged tool call ceilings, 60-second timeout, zero automatic retries, shared output reminder. No separate parameter comparison. Original Agent, benchmark, and official evaluator unchanged. Only an exact newly authorized frozen plan may launch provider requests.

## Evaluation

Primary: JRA, CA, FA and independent blinded evidence assessment (B/M/L/D), reporting abstentions and material evidence limitations. Preserve official process metrics; full-receipt supplementary MC/EOC/ECR/EE include chronological automatic reads without modifying the historical scorer. Coverage is not causal sufficiency. Report paired CDEA vs native, combined vs CDEA, ASRS-only vs native and interaction descriptively; bootstrap intervals at case level are descriptive only. No missing-arm imputation. Report accepted wrong and rejected correct drafts separately if scoreable, not as proof of sufficiency. Secondary: tokens, model/tool calls, latency, redundant/invalid actions. No target for competition trigger frequency: only genuinely observed material alternatives justify discrimination.

Seal original prompts, responses, receipts and traces with independent encryption before evaluation. Produce strategy-blinded evidence packets and private mapping; human assessments remain uncollected until independently performed. Never feed scores, labels or expected trajectories to diagnostic code. No direct causal attribution of differences vs earlier rounds because both algorithm and model request configuration changed.

This protocol and offline preflight do not authorize real LLM calls.
