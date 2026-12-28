#!/usr/bin/env bash
# Model construction disabled for paired replay.
set -euo pipefail
p=research/rca_evidence
PYTHONPATH=$(python -B "$p/runtime/rca_layout.py" --tests)
export PYTHONPATH PYTHONDONTWRITEBYTECODE=1
tmp=$(mktemp -d)
trap 'rm -rf "$tmp"' EXIT
python -c 'import block_models88,unittest;unittest.main(module=None)' \
    test_integrated93 test_cdea_gap_guidance test_evidence88 test_contrast89 \
    test_discriminate90 test_placement_notice91 test_placement_sets92
for seed in 12 33; do
    PYTHONHASHSEED="$seed" python -c 'import block_models88,runpy;runpy.run_module("replay93",run_name="__main__")' > "$tmp/replay.json"
    cmp "$p/experiments/results/INTEGRATED_GUIDANCE.json" "$tmp/replay.json"
    echo "Matched native delivery audit (seed $seed)"
done
