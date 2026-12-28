# ASRS unified proof and condition-obligation refactoring

## Boundary
Baseline: 26d37b3f290759edf1414334b1d9dc76d431a2ba. Preserve original Agent, Benchmark, CDEA selection strategy, official evaluator, historical experiments and global X. No real model requests in this stage. Domain semantics and existing certificate output shape are preserved for valid proofs.

## Condition obligations
The validators explicitly declare B/M/L targets for selected read batches; the planner carries these declarations into the graded runtime. The state records the associated current-batch acquisition status separately from logical truth, source references and scope. An untagged batch is not assigned to a condition by inference. Identity discovery is not binding. A local discrimination read is not a global X test. The reservation and actual admitted pool are respected. This is NOT a complete dependency graph or a guarantee of reaching a future proof. Unassessed conditions and unavailable observations are not refutations.

## Common proof contract
asrs_proof.py introduces a common typed LocalProof and DiscriminationObligation over seven capture-scoped certificate domains; six evidence-pattern categories describe their relationships. Existing domain-specific validators still establish causal semantics, then the shared contract checks scope, B/M/L, unchanged global X, nonempty referenced counterwitnesses, receipt membership and disjoint partition of the declared competitor domain into witnessed and outside-domain causes. The partition is not an exhaustive fault universe. The common wrapper is used by bounded_certificate at the actual decision boundary.

asrs_predicates.py introduces nonempty-domain numeric bound violation and finite-domain partition checks. Capacity and quota proof verification reuse the numeric predicate without merging their object/causal semantics. Other evidence-pattern categories retain their domain-specific logic; they are not yet generic inference engines.

## Regression and correction
CI 48054569678: 328 unit tests passed, native replay initially failed due to the new receipt type check rejecting automatic negative observation IDs. Repaired the contract to treat signed nonzero integer identifiers as opaque receipts; no evidence admission or causal guard removed. CI 48055014823 at e94ad232759fe07405e5a4498e4f27d6674f8b18: 328/328 tests, case-specific shortcut audit and native replay passed. Native probe receipt -1 occurred in actual coverage [-1,1,2,3], probe accepted; multi-candidate recovery, absolute capacity and quota replays accepted. No real model calls.
Two additional shared predicate tests submitted at 897e9dc1924d543f0ab1f191f76930af4849f1ef; CI 48055140085. Results are governed by the actual CI run, not by this document.

## Next
Finish typed evidence obligations/dependency semantics, then implement a common multi-state rival relation interface and unified stop controller with paired fixed-prefix replay. Do not infer independence from distinct objects or missing edges. No online probability-risk threshold.
