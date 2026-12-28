# Independent semantic comparison development pilot

This is not the eighth full-Agent experiment. Do not use its results as final test-set
accuracy. The cohort has already been inspected during development. Never tune rules
to individual cases. A later independent evaluation is required.

The frozen protocol is `semantic_pilot_protocol.json`. Three views of 26 matched
targets use the same model, temperature 0.6, output cap 2048, and instructions.
The cap is exactly 78 requests, no retries. Model responses are compared using the
existing JRA function only after inference. The semantic module does not authorize
native acceptance.

## Offline preparation (Git Bash or Linux/macOS shell)

From the root of the checked-out research branch, with Python 3.11:

```bash
git rev-parse HEAD
python -m pip install -r research/rca_evidence/runtime/requirements.txt
R=research/rca_evidence/runtime
# Use a new directory outside the public repository.
P="$(mktemp -d)"
chmod 700 "$P"
python "$R/semantic_comparison_cohort.py" prepare --output "$P/cohort"
python "$R/semantic_comparison_ablation.py" prepare --cohort "$P/cohort" --output "$P/views"
python - "$P" <<'PY'
import json, sys
from pathlib import Path
p=Path(sys.argv[1])
protocol=json.loads(Path("research/rca_evidence/archive/native_pilots/semantic_pilot_protocol.json").read_text())
manifest=json.loads((p/"cohort/manifest.json").read_text())
design=json.loads((p/"views/design.json").read_text())
assert manifest["manifest_id"]==protocol["cohort_manifest_id"]==design["parent_manifest_id"]
assert len(manifest["items"])==protocol["cases"]
print("Frozen manifest:", manifest["manifest_id"])
print("Design ID:", design["design_id"])
print("Private output directory:", p)
PY
```

Stop if the identity differs; do not substitute a new cohort into this protocol.

## Explicitly authorized inference

Only run this after offline checks pass and you have explicitly decided to spend
the 78-request budget. Configure `RCA_API_KEY` privately as an environment
variable; never paste credentials into the repository or logs. Use an approved
endpoint. The local process sends the selected evidence packets to that provider.

```bash
export RCA_API_BASE="https://dashscope.aliyuncs.com/compatible-mode/v1"
DESIGN_ID="$(python -c 'import json,sys;print(json.load(open(sys.argv[1]))["design_id"])' "$P/views/design.json")"
python "$R/semantic_ablation_run.py" \
  --cohort "$P/cohort" --views "$P/views" --output "$P/runs" \
  --design-id "$DESIGN_ID" --max-requests 78 --review-tokens 2048 \
  --model qwen3.8-flash --temperature 0.6 --qwen --authorize-live
```

The runner rotates arm order, records every attempted dispatch and stops on
fatal provider rejection. Do not automatically rerun a partial experiment.
If the provider stops the run, inspect the recorded attempts and distinguish
unattempted requests from invalid responses.

## Post-response scoring and retention

```bash
python "$R/semantic_comparison_ablation.py" score \
  --cohort "$P/cohort" --output "$P/views" --runs "$P/runs" \
  > "$P/paired-score.json"
```

Keep the full private directory, including cohort and views manifests, packets,
plans, execution journal, per-arm model journals, attempts, summaries and
paired-score.json. The repository is public. Do not commit or upload raw model
responses, source packets, secrets, or prompts to public Actions artifacts.
Report only aggregate results, actual model IDs, requests, known token usage
and missing-usage counts. Do not treat missing responses as semantic uncertainty.
No code acceptance policy should change before the comparison has been evaluated.
