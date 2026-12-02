# RCA evidence foundation v0.1 — 57 mechanisms

Research-only module for the two algorithms in the thesis proposal: adaptive evidence acquisition and attribution-verified stopping. Original agents, benchmark cases and evaluator are unchanged. Source baseline: ec1d4f38b952a4dcb057af094290b4d35128c100.

## Resources
- evidence_rules.json: all 57 public root-cause IDs and target types from agents/cloudops_agent/runtime/contracts.py; 57 support, 57 refutation, 57 attribution bundles; competitor hints and source pointers. Attribution rules are deliberately stored with their mechanism rules to avoid duplicated definitions.
- information_items.json: 44 semantic information types, 15 binding types and scope contract.
- tool_capabilities.json: 12 diagnostic tools, 13 schema variants, 29 parameterized check templates, conditional derivation hints.
- object_relations.json: 19 scoped relation definitions.
- observation_policy.json: provenance, completeness, ambiguity and redaction requirements.
- validators.py: four-valued evidence adjudication, attribution gate, three-way stopping, forward reachability/backward dependency check selection over pre-grounded inputs.
- test_validators.py: synthetic tests across all 57 mechanisms, catalog integrity, ambiguity, scope and planning.

## Coverage and limitations
100% means mechanism specification coverage, not working raw-output predicate coverage or measured RCA accuracy. All rule conditions are human-readable semantic specifications, not automatically executable predicates. 16 mechanisms have explicitly limited observability under the stock tools; the other 41 are conditional, not guaranteed solvable. Four information items (api_contract, backend_binding, db_capacity, event_link) have no direct check producer; conditional derivation hints are not executable or exhaustive. The source pointers for the 40 public knowledge templates are review leads, not claims of individual source validation. The remaining rules rely on proposed general domain semantics and require review.

The normalized evaluator trusts an upstream semantic verifier for assessment validity, object binding and competitor exclusions. It does not parse raw tool returns or verify semantic truth. A normalized synthetic test does not establish a rule's real-world correctness. The classifier is conservative but not a replacement for an actual structured tool-status adapter. GetResources/DescribeResource may synthesize absence on a cache miss; CheckServiceConnectivity returns Connection failed on a miss. Expose requested-query provenance only, never the full cache index. Logs may be aggregated or lack time scope. Static configuration is not actual listener evidence. No arbitrary metric/trace/DNS query is exposed by the stock catalog. Do not expose secret values.

## Mapping to proposal
Eq. 1: scoped observations, facts, relations, hypotheses, propositions and executed checks. Eq. 2: OR of support/refutation bundles, AND within each bundle; S/R/U/C. Eq. 3–5: instantiate only valid checks with scoped keys; use potential outputs for planning, never as verified facts; choose direct checks then forward/backward dependencies and lexicographic ranking. Eq. 6–8: verify binding, local mechanism, event link and relevant non-equivalent competitors; accept unique eligible conclusion, continue when budget and feasible checks remain, otherwise abstain. Competitor hints are not exhaustive or mutually exclusive. Deduplicate only verified equivalent hypotheses. The planner does not automatically instantiate check templates or derived predicates; a future integration layer must handle these and unsupported observations.

## Validation
Run from repository root:
    python -m unittest discover -s research/rca_evidence -p 'test_*.py' -v

The files were read back from GitHub and catalog references checked (57 unique rules, 12 tools, 29 templates, zero missing references or unbound argument placeholders). Python tests are supplied but have not been executed in the authoring environment. No actual incident replay has been performed.

## Next implementation gates
1. Build a provenance-preserving adapter, per-tool parsers, concrete semantic predicates, entity and event correlation, and scoped check instantiation using the actual runtime registry.
2. Add independently reviewed positive, negative, conflict, ambiguous and competing-event fixtures for each mechanism, then replay development cases only. Track mechanism-level observability and evidence coverage.
3. Freeze rules and data splits before held-out experiments. Keep per-case metadata labels, golden trajectories, and reference evidence graphs strictly offline; none were used to construct these rule definitions. Do not use hidden fault_category to select candidates; share the benchmark's actual tool-interface variants across baseline and proposed methods.
4. Adapt benchmark Submit output without misrepresenting Abstain as supported diagnosis. Report outcome accuracy, selective risk/coverage, evidence closure, false acceptance, tool calls, tokens and latency. Ablate shared knowledge vs acquisition and stopping to isolate effects.
