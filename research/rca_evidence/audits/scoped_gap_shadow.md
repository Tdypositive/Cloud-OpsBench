# Scoped gap recovery shadow

This is an offline research prototype. It has no runtime import, tool executor,
model call, prompt change, budget input, ranking rule, or Submit authority. Its
output is not an acceptance decision or a claim that an observable is absent
from the environment.

## Contract

- Index independent records by an immutable diagnosis/ledger identity plus the
  existing five-field question key `(goal, window, entry, target, dimension)`
  and precise missing predicate. A foreign window, object or diagnosis cannot
  update or restart another gap. Numeric receipt references are ledger-local.
- `testable` requires a current independently verified registered contract, all
  observed basis references, and visibly different observable outcomes with
  distinct consequences for the comparison. Only a trusted adapter may mint
  these typed inputs. This module does not validate raw tool outputs.
- `blocked` preserves why an identifiable scoped check cannot now be dispatched.
  It is distinct from a verified current capability with no admitted offer and
  from no validated capability in a complete current view. An incomplete
  current view is unknown; silence does not revoke an old contract or rearm a
  notice. A verified withdrawal or omission from a complete view changes the
  current capability state, not what previously happened.
- A new capability is not new empirical evidence. A scope-bound, independently
  validated comparator receipt can advance the evidence record only when its
  complete prerequisite basis is visible and includes its own current receipt.
  Unknown, unavailable, context-only, foreign, partial-basis and semantically
  identical results cannot. An adapter must verify independence, exact scope,
  receipt timing and meaning before providing the typed frame.
- Emit each routine advisory at most once per semantic revision. A verified
  same-scope evidence or capability change, not a new file name, token count,
  or sibling question, can create a new revision. Unchanged conflict notices
  stay deduplicated across unrelated revisions and conflicts remain explicit
  even when another action is testable. The view reports separately whether
  the request was stalled. Input order does not affect the result.

An instrumentation-only change is enough if the objective is to keep the
existing capability boundary visible alongside `synthesis_handoff`. A
pre-dispatch policy would be different work: the existing runtime may run
ordinary/recovery acquisition before the stall projection and has shared
frontier behavior. This prototype must not be wired to actions unless a
separate adapter, native replay and protected-source review establish
noninterference. Neither a phase label nor a receipt in this shadow ranks or
excludes a cause.

## Verification

```sh
python -B -m unittest discover -s research/rca_evidence/audits -p test_scoped_gap_shadow.py -v
```

The 21 tests use only Python's standard library. The trajectory-derived fixtures
encode bounded facts from the existing
[performance/24 archive audit](https://github.com/Tdypositive/Cloud-OpsBench/actions/runs/49164627335)
and [held-out local-proof audit](https://github.com/Tdypositive/Cloud-OpsBench/actions/runs/49191756083).
They are **not** a re-run of the private archives, not native execution, and not
evidence of token savings or a JRA improvement. The performance fixture exposes
an action receipt to the following request, not its own request, and keeps three
direct evidence gaps unresolved through the archived pattern of invalid,
unavailable, context-only and B-only results. The local-proof fixture credits
the complete visible evidence basis only to its own scope. Independent node and
selector fixtures ensure that an eligible sibling question does not rearm the
network question.

No credentials or model provider are needed; no workflow or release was added.
