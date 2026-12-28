# ASRS experimental submission policy

Set `best_effort=True` in `runtime/native_treatment.execute` with ASRS enabled.
Runs with the default `False` retain the previous policy. The experimental
arm records `ranked_observable_v1` in its results and submit events.
Use the same CDEA configuration, cases, model and budgets for the control.
The baseline, CDEA-only arm and official scoring are unchanged.

## Scope

The new code path covers an existing top draft whose mechanism was absent from
a complete source assessment that indicated one or more other mechanisms.
A missing mention alone is inconclusive. A stopped, object-bound, conflict-free
draft must still pass the existing checks for open obligations, actionable
evidence and material competitors. Missing source data or missing directed
request-failure witnesses cannot open this path.

A separate comparison uses full observed source, validated spans, the
symptom and numbered incident witnesses. It must identify a specific lead
operation and explain every alternative against the selected witnesses.
The program validates references and quoted text. Semantic correctness
remains a model judgment. A negative or inconclusive comparison ends the
attempt. A positive ranking requires the ordinary final review of the same
fresh draft and unchanged evidence. The ranked route may use one comparison
and one final review out of the shared budget. No independent condition is
upgraded by this model judgment. Look for `ranked_submission.confirmed=false`
in reviews, and count accepted ranked drafts as submissions in official scoring.

In the same experimental policy, a direct node retransmission alert plus
an independent placement join for a slow service from that window can bind
the node identity B. Neither placement nor retransmission distinguishes
network delay from packet loss. Missing placement inputs can be requested as
a joint batch through the existing acquisition controls. In ASRS-only mode
the diagnostic model retains tool control.

## Offline checks and evaluation

Run `python -m unittest discover -s research/rca_evidence/runtime -p 'test_*.py'`
and `python research/rca_evidence/audits/diagnosis/evidence_progress_replay.py` from
the repository root. Submit-hook tests use scripted review responses.
The snapshot replay checks candidate inclusion, target and other node
bindings and unchanged M/L/X. Neither measures model accuracy.

For paired real runs, record official JRA, coverage, accuracy conditional on
submission, wrong submissions, correct drafts lost to abstention, corrected
drafts, actual tool calls and billed tokens. Separate malformed executions
from evidence rejections. Report node identity and source re-ranking effects
separately. Inspect non-target bindings and negative cases on held-out data
before considering a default change.
