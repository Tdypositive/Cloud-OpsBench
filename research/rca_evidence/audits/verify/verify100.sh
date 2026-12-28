#!/usr/bin/env bash
set -euo pipefail
p=research/rca_evidence
PYTHONPATH=$(python -B "$p/runtime/rca_layout.py" --tests)
export PYTHONPATH PYTHONDONTWRITEBYTECODE=1
tmp=$(mktemp -d)
trap 'rm -rf "$tmp"' EXIT
python -c 'import block_models88,unittest;unittest.main(module=None)' test_state100 test_remind99 test_opportunities98 test_questions97 test_address96 test_integrated93 test_cdea_gap_guidance
for seed in 12 33; do
  PYTHONHASHSEED=$seed python -c 'import block_models88,runpy;runpy.run_module("replay100",run_name="__main__")' > "$tmp/results.json"
  python -c 'import json,sys; print(json.load(open(sys.argv[1]))["all"])' "$tmp/results.json"
  cmp "$p/experiments/results/STATE_GUIDANCE.json" "$tmp/results.json"
  echo "Reproduced phase 100.1 paired v3 state delivery, seed $seed"
done
