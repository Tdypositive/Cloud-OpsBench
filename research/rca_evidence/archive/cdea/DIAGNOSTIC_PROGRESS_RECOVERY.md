# Pre-submit diagnostic progress recovery (experimental)

The sixth pilot showed long sequences of repeated normalized requests before Submit.
The initial intervention is intentionally narrow: use the actual diagnostic history
and detect repetition without a new observed receipt. The observed receipt is only a
proxy for progress; it does not prove semantic sufficiency, and this version does
not detect every form of candidate or evidence-state stagnation.

- The frozen plan supports off (default), shadow (telemetry only), and guidance.
- The first repeated named request in an unchanged receipt epoch triggers a notice
  once it has occurred twice; alternatively two consecutive unparsed invalid outputs
  trigger protocol guidance. A new receipt resets the local attempt counts; internal
  actions reset the streak. The first Submit ends the scope. Aliases use the existing
  wire identity, not inferred intent or case-specific rules.
- Guidance is appended only to the next native diagnostic action prompt, not to
  numbered reviews. It asks for a different admissible action or a materially
  corrected request, permits justified transient retry, and preserves the original
  stop policy. It never invents a candidate, executes a replacement tool or forces
  a submission/abstention. The existing tool/model safety ceilings remain unchanged.
- A label-free journal event records mode, reason, attempt count and history
  position. No exact action arguments or prompts enter the aggregate audit.
- The native scripted fixture exercises the real request path; it is not evidence
  of live improvement. Later matched off/shadow/guidance experiments must assess
  no-progress streaks, correctness, premature submissions, acceptance, completion
  and actual costs. Do not reissue the sixth paid run.

Use --progress-recovery shadow or --progress-recovery guidance when preparing a
new frozen experiment plan. The mode is shared by all arms in that plan; off is the
historical comparison. A dedicated same-revision paired study remains necessary.
