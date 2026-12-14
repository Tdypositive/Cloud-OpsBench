# Cloud-OpsBench continuous development scorecard

Scope: the owner-authorized development series starting 2026-12-14 19:53 UTC+08, through the single unsettled auxiliary call. This is an audit of completed GitHub Actions reports, not a new experiment, causal estimate across versions, or a formal independent test set. A case without a valid native submission is not silently declared a scored wrong answer. Different frozen revisions are not treated as one method exposure. No observation, prediction, label or official score was modified.

## R1: Original Agent vs Original Agent + CDEA

These are the exact within-run cases with both sides officially scored. All seven are concordant successes.

| Case | Original JRA | CDEA JRA | Original tokens | CDEA tokens | Run |
|---|---:|---:|---:|---:|---|
| Code defect 47 | 1 | 1 | 96,608 | 129,796 | [49290533765](https://github.com/Tdypositive/Cloud-OpsBench/actions/runs/49290533765) |
| Code defect 10 | 1 | 1 | 66,089 | 33,540 | [49294531557](https://github.com/Tdypositive/Cloud-OpsBench/actions/runs/49294531557) |
| Code defect 93 | 1 | 1 | 105,466 | 49,092 | [49294531557](https://github.com/Tdypositive/Cloud-OpsBench/actions/runs/49294531557) |
| Service 22 | 1 | 1 | 64,679 | 59,802 | [49310303067](https://github.com/Tdypositive/Cloud-OpsBench/actions/runs/49310303067) |
| Service 32 | 1 | 1 | 87,748 | 41,945 | [49310303067](https://github.com/Tdypositive/Cloud-OpsBench/actions/runs/49310303067) |
| Service 17 | 1 | 1 | 57,663 | 53,145 | [49314966577](https://github.com/Tdypositive/Cloud-OpsBench/actions/runs/49314966577) |
| Service 18 | 1 | 1 | 123,723 | 56,421 | [49314966577](https://github.com/Tdypositive/Cloud-OpsBench/actions/runs/49314966577) |
| **Scored** | **7/7** | **7/7** | **601,976** | **423,741** | 0 discordant outcomes |

The recorded total is lower by about 29.6% across these seven pairs. This is descriptive and does not establish a stable cost effect or accuracy improvement. The set has a ceiling, and one case used more tokens with CDEA. An incomplete R1 attempt, Infrastructure 13, is excluded: the original scored correctly and CDEA did not finish in [49280785743](https://github.com/Tdypositive/Cloud-OpsBench/actions/runs/49280785743). Exclusion is not a favorable result for CDEA.

## R2: Incremental ASRS effect after CDEA

These are cases where the two development arms started and CDEA received an official score. Failure to submit is visible in the table, not counted as an official JRA=0.

| Case | CDEA official | CDEA + ASRS original run record | Run |
|---|---|---|---|
| Code defect 32 | Correct, JRA=1 | Abstained, no official JRA | [49302401308](https://github.com/Tdypositive/Cloud-OpsBench/actions/runs/49302401308) |
| Service 20 | Correct, JRA=1 | Abstained, no official JRA | [49302401308](https://github.com/Tdypositive/Cloud-OpsBench/actions/runs/49302401308) |
| Code defect 96 | Correct, JRA=1 | Executed but invalidated by a stale runtime validation assumption; no original official JRA. A separately revalidated frozen trace scored 1 in a retrospective run. | [Original](https://github.com/Tdypositive/Cloud-OpsBench/actions/runs/49319941833), [retrospective](https://github.com/Tdypositive/Cloud-OpsBench/actions/runs/49325877596) |
| Code defect 21 | Wrong fault type, JRA=0 | Correct first draft retained, JRA=1 | [Original](https://github.com/Tdypositive/Cloud-OpsBench/actions/runs/49322628423), [draft lineage](https://github.com/Tdypositive/Cloud-OpsBench/actions/runs/49325635699) |

Only Code defect 21 has two original live official scores in this R2 subset. Its single pair is a win versus CDEA but not proof of live draft correction: both traces differ before submission and the successful joint first draft was not rewritten. The two abstentions and one originally unscored execution prevent treating a one-pair comparison as generally beneficial. This series has no fully scored within-run Original-vs-joint comparison from which to infer overall gain. The stopped/incomplete auxiliary runs are not additional accuracy cases.

## Keep process evidence separate

- R1 development replay: complete CDEA comparison inputs were demonstrably visible without extra reads; the modified prompt has not yet received a new model response.
- R2 development replay: a controlled incorrect draft was withheld and a comparison-based revision suggestion reached the next model request; no live revision was submitted.
- One auxiliary exact comparator request remains unsettled; no known usage from it is included in recorded actual totals, and no retry or new provider calls are inferred.
