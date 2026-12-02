# RCA Evidence Agent v0.2 (research prototype)

An isolated Cloud-OpsBench research implementation of adaptive critical-evidence
acquisition and attribution-verified stopping. Baseline source: ec1d4f38b952a4dcb057af094290b4d35128c100. Original agents, benchmark cases and evaluation code are not modified.

## Contents

| File | Role |
| --- | --- |
| evidence_rules.json | 57 mechanism specifications, each with support, refutation, attribution and competitor hints |
| information_items.json | 44 semantic information types and 15 parameter-binding types |
| tool_capabilities.json | 12 tools, 13 schema variants and 29 check templates |
| object_relations.json / observation_policy.json | 19 scoped relation definitions and evidence admission policy |
| adapter.py | Native snapshot queries, schema validation, requested-query provenance, common credential redaction |
| predicates.py | Strict resource-table/describe parsing, Kubernetes quantities, quota arithmetic (five local support gates), deployment zero-replica gates |
| semantic.py | All 57 rule specifications interpreted by proposal/review passes with exact citations, scoped facts, structural checks, numeric gates and re-review of earlier claims |
| validators.py | Four-valued normalized reference evaluator and forward/backward acquisition selector |
| agent.py | Online state, grounded check instantiation, adaptive planning, Accept/Continue/Abstain control |
| run_case.py | Standalone model-backed replay of a case |
| evaluate.py | Offline outcome and process evaluation; reads labels only offline |
| test_*.py | Structural, synthetic and native snapshot regression tests |

## Run

From repository root, Python 3.11 or compatible:

```bash
python -m pip install -r agents/cloudops_agent/requirements.txt
python -m unittest discover -s research/rca_evidence -p 'test_*.py' -v
```

Set OPENAI_API_KEY in your environment (never commit it). OPENAI_BASE_URL is
optional for an OpenAI-compatible endpoint. Use an approved endpoint for any
non-public data: common credential redaction is not a complete data-loss
prevention solution. Secret payload queries are blocked.

```bash
python research/rca_evidence/run_case.py \
  --case benchmark/boutique/admission/1 \
  --system boutique --variant v1 \
  --model YOUR_MODEL_ID --max-checks 20 \
  --output results/rca_evidence/development_case.json
```

TrainTicket uses `--system trainticket --variant v2`. Match the exposed schema
of the original baseline, including the V2 variant in Boutique code-defect
experiments. Do not use category as an input to the hypothesis generator. The
runner reads only metadata.query and metadata.namespace and uses an opaque
snapshot ID. The prompt does not contain the case directory, root-cause label,
golden trajectory, evidence graph or cache index. A case path is needed by the
tool backend but must not be given to the model.

The output includes a single accepted prediction or null, decision/stop reason,
recorded tool calls and status, scoped facts with actual quotes, evidence
predicates, competitor exclusions, binding conflicts, revoked claims and token
accounting. Abstain is preserved, not converted to a fabricated Top-3 Submit.
This is a separate entry point, not a patch to the original ReAct run.py.

## Offline evaluation

Use a JSON manifest containing a list of objects, each with result and annotation
paths relative to the manifest. Annotation is an original process-label
milestone.json. Example (paths relative to repository root):

```json
[
  {
    "result": "results/rca_evidence/development_case.json",
    "annotation": "process-label/boutique/admission/1/milestone.json"
  }
]
```

```bash
python research/rca_evidence/evaluate.py --manifest manifest.json --output results/evaluation.json
```

Reports unconditional JRA (abstentions incorrect), coverage, selective accuracy,
selective risk, false acceptance, evidence closure and milestone/order coverage
using the original evidence matcher, tool calls and token counts. Only
recorded observations can receive process evidence credit. Apply the same
status filtering to baselines when comparing. Cases needing manual review
remain flagged. This adapter uses the annotation.result fault_object/root_cause
schema; confirm label normalization and case identity on the development split
before publication.

## Method and trust boundaries

The online state retains observations, scoped facts, parameter bindings,
hypotheses, predicates, executed checks and review history. Source strings
are data, not instructions. Each semantic assertion cites verbatim text from
recorded tool responses, and the independent review pass is asked to verify
the exact scope, condition and identity. The program rejects nonexistent
citations, invalid sources, missing information items and invalid bindings.
Previously admitted predicates, scope and exclusions are re-reviewed as
new observations arrive. The model passes are separate calls, not statistically
independent or guaranteed correct. The semantic layer is an inference-time
hybrid verifier, NOT 57 independent deterministic fault algorithms.
Structured fact values and scope still require semantic review.

The numeric gates add concrete arithmetic for quota support and deployment
replica checks. Other mechanisms require semantic review; deterministic
parsers/predicates can be added without changing the rule catalog. The
acquisition algorithm selects a check from current grounded bindings and
potential outputs, with abstract reachability and backward dependencies;
fallback inventory and relevant additional checks are used when needed.
Predicted outputs never become evidence automatically. A conflict or
unverified competitor prevents acceptance. Competitor hints are not exhaustive,
and the single-root assumption needs validation. Current candidate and binding
representation is bounded and conservative, not a general multi-root or
multi-instance reasoning engine.

The original snapshot interface can synthesize NotFound/empty responses on
cache misses and Connection failed on missing connectivity keys. The adapter
tracks actual native cache reads per call; ambiguous empty/filtered resource
responses remain unresolved. It exposes query status only, not unqueried
data. Time scope and completeness are not inferred from cache hits.
No arbitrary raw metric/trace/DNS query is exposed by the stock tools;
16 mechanisms have explicitly limited observability in the v0.1 catalog.
The other 41 are conditional, not proven solvable. Full rule definition coverage
does not imply empirical coverage. Source pointers for public fault knowledge
templates are review leads, not individual verification claims.

## Testing and limitations

GitHub Actions runs syntax compilation and unit/native replay tests without
model credentials. Native smoke tests query one existing Boutique development
snapshot and distinguish actual cache hits from synthetic failure outputs.
They do not run a complete LLM diagnosis. Full model-backed replay, semantic
accuracy calibration, separate independent reviewer evaluation, rule-specific
positive/negative/contradiction fixtures, baseline comparison, ablations, and
held-out results have not been completed. Inspect the Actions status for the
exact tested commit. Do not report test pass rates as RCA accuracy.

Before experiments, freeze rules and split, use matched model/tool budgets,
compare shared-knowledge-only baselines, report model token/time overhead,
and include abstentions in unconditional metrics. Keep per-case labels,
golden trajectories and reference graphs strictly offline.
