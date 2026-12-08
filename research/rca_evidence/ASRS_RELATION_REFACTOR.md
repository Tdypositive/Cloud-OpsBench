# ASRS pairwise relation and stop-obligation refactoring

Baseline 897bfde01d4f3ab4d6a8eb7d31155c8e117431fb. Previous common proof baseline CI 48055140085: 330 tests, generalization audit and frozen native replay passed.

## Relation and obligation are distinct
asrs_relations.py exposes five relation types and five obligation types. The existing exact same-scope partial placement and older rejection/current account witnesses are retained; both require matching certificates before bounded acceptance. Positive bound same-effect competitors block; positive cross-scope candidates retain UNKNOWN relation but a BLOCKING obligation. Local refutation is not independence. Missing scope or topology is not evidence of independence. No constructor presently establishes independent incidents. A conflict blocks regardless of other condition states. Relation classification is now used by graded_decide; old strict/BML policies remain untouched. Conflicts are counted separately from ordinary material rivals, which may change overlapping historical telemetry counts, not acceptance qualification. The stop_obligation field describes pre-certificate obligations; bounded_predicate_discriminated and certificate fields remain the separate record of finite predicate discharge. Open-set uncertainty remains explicit.

## Acquisition alignment
The graded planner now admits legal local reads for cross-family candidates with B/L supported and M unknown, in addition to B/M supported and L unknown. It uses the shared relation classifier for blocking evidence-backed candidates. Draft and same-family identity-discovery offers are admitted under the same existing observation-anchor, schema, deduplication and budget checks. These are read opportunities, not evidence or a guarantee of future resolution. Strict and autonomous strategies remain unchanged. CDEA and direct_fill see the same pool.

## Validation
CI 48055594824, revision 1ad0d65: 335/335 unit tests including five relation tests, 1024 synthetic condition/scope/provenance combinations, native frozen replay and generalization audit passed. Native capacity, creation, multi-candidate recoveries retained acceptance. Additional integrated assertions, allowlisted relation counts and acquisition eligibility tests at 728e170; CI 48055931222 pending at time of writing. No new paid LLM calls. Original Agent, Benchmark, official scorer, CDEA selection strategy, historical scoring, global X unchanged.

## Next
Unify proof-qualified candidate selection and feasible evidence/repair/review actions into a stop-controller interface; build fixed-prefix comparisons and distinguish actual incorrect rejection from evidence insufficiency. Do not interpret a finite local certificate as proof of global incident uniqueness, nor introduce online probability-risk thresholds.
