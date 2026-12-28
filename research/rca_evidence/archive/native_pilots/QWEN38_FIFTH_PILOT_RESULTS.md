# Qwen 3.8 Flash fifth matched development pilot

## Provenance
Exact revision d87355998c645d34fe92ab7885e94de193362194. Run 48059369081, job 147453125878, success all steps. Artifact 16166923365, SHA-256 2acf60fb64c7298cbca30e0a64cbdd72902590a6059a4686bcbe9e913b592216 verified against downloaded bytes. Files plan, preflight, provider-probe, score and runtime-audit; score embeds identical pre-scoring audit. Provider requested and returned qwen3.8-flash. 350 tests and frozen replay passed. Same eight exposed development cases, four arms, 20 tools/30 model calls, 550 completion tokens, temperature .6, seed 20261208. 32/32 scored, no missing. Not independent validation. No raw prompts/traces in artifact; exact live decisions cannot be reconstructed.

## Official outcomes and costs
|Arm|JRA|Correct accepted|Wrong accepted|Abstain|Max steps|Mean charged tools|Mean models|Mean total tokens|Mean elapsed s|
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
|A direct_autonomous|.875|7|1|0|0|4.125|6.125|41246.875|16.3358636|
|B cdea_autonomous|.5|4|3|0|1|5.125|9.125|98254|31.1104462|
|C direct_graded|.75|6|0|2|0|6.625|8.125|62007.25|22.4814756|
|D cdea_graded|.625|5|0|2|1|7|10.375|85380.125|29.6932066|

Total 183 charged tools, 270 model calls, 2295106 tokens, 796.9679364 sum elapsed seconds, excludes interface probe. All 32 usage/elapsed complete. Fourth round C/D JRA .625/.625; fifth .75/.625. Same eight exposed cases, stochastic trajectories, no causal attribution of change to individual components. CDEA remains unstable: B drops .875 -> .5; D does not improve. A->C: 5 correct remain, 2 correct become unaccepted, 1 wrong becomes correct. B->D: 4 correct remain, 1 wrong becomes correct, 2 wrong become unaccepted, 1 unaccepted remains. Do not infer same evidence trajectories.

## Terminal draft correctness (supplementary only)
C: 8/8 scored drafts correct, 6 correct accept, 2 correct abstain, FRR_correct 2/8=25%. D: 7/8 terminal drafts scoreable, 5 correct accept, 2 correct abstain, FRR_correct 2/7=28.57%; one max_steps excluded, no submit/review event. Combined 15/16 scoreable, 15/15 correct, 4/15 correct rejected, 4/4 rejected drafts correct. These are neither official JRA nor evidence-sufficient over-rejection. Ground truth used ONLY post-run. No provisional outputs. No errors among 11 accepted; small exposed set cannot establish zero risk.
 
## Per-case remaining issues
C and D startup/55: B supported, M/L/X unknown, bound scope, template warning match true, secret warning true, link limit secret_absence_not_independently_verified. No validated read offer; remaining tools15 each, remaining models23/27. C had zero stop-triggered reads, D three. C and D performance/1: B/M/L/X unknown, no scope, aggregate context unverified, no validated read offer; remaining tools13 each, models21/20. Both families produced correct terminal draft twice but current evidence insufficient under validated policy. No X-only refusal. D admission/12: 30 model calls,9 tools, no submit/review event. B same case:30 models,13 tools,no ASRS event expected. C admission/12 accepted. D's loss is pre-submit model exhaustion, not stop-gate refusal. Raw traces unavailable; no claim about exact loop or CDEA causal mechanism.
All 11 accepted bounded local, global X unknown. 34 stop-triggered reads,12 redrafts,11 reviews,11 accepts,4 abstain transitions,0 repair transitions. 4 alternative_recovery planning events, all in the 4 terminal refusals, none selected/reachable batch. 34 feasible snapshot comparisons, identical CDEA/direct selections. Other advisor plan comparisons differ 11/86 overall (A2/19 B2/15 C3/28 D4/24); not trajectory causal evidence.

## Decision
No sixth paid pilot until specific improvement is verified. Review raw observability bounds for startup/performance, not labels or case-specific rules; do not equate correct guess with sufficient proof. For remaining submission exhaustion, collect safe pre-submit event categories in future and inspect CDEA advice/prompt/budget behavior via controlled replay. Keep ASRS gate frozen for CDEA attribution. Distinguish source-limited, no validated offer and budget exhaustion; no proven complete path or independent evidence adjudication. Preserve original Agent, benchmark, official scoring and research objective.
