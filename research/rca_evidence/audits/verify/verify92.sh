#!/usr/bin/env bash
# Run at repository root in a prepared offline environment.
set -eu
p=research/rca_evidence
export PYTHONDONTWRITEBYTECODE=1
PYTHONPATH=$(python -B "$p/runtime/rca_layout.py" --tests)
export PYTHONPATH
tmp=$(mktemp -d)
trap 'rm -rf "$tmp"' EXIT
python -c 'import block_models88,unittest;unittest.main(module=None)' test_blind_event_attribution test_blind_event_score test_blind_event_repeat test_blind_event_repeat_score test_blind_event_mechanisms test_blind_event_evidence test_blind_event_coverage test_blind_event_scope test_blind_event_binding test_blind_receipt_specificity test_blind_three_arm test_blind_three_history test_blind_three_main test_blind_three_outcomes test_blind_three_diagnostics test_blind_three_suffix test_blind_three_roles test_blind_three_sets test_blind_three_continuation test_blind_three_lineage test_object_trajectory test_object_counterexamples test_prefix_creation test_prefix_horizon test_candidate_context82 test_placement_contrast83 test_placement_window84 test_purpose85 test_creation_purpose86 test_asrs_creation_certificate test_cdea_creation_contrast test_gap_native81 test_cdea_gap_guidance test_quiet_native79 test_quiet_recovery test_quiet_continuation test_quiet_decision test_quiet_decision_score test_cdea_quiet_placement test_cdea_event_delivery test_controller87 test_evidence88 test_contrast89 test_discriminate90 test_placement_notice91 test_placement_sets92
for seed in 12 33; do
    PYTHONHASHSEED="$seed" python -c 'import block_models88,runpy;runpy.run_module("replay92",run_name="__main__")' > "$tmp/replay.json"
    cmp "$p/experiments/results/PLACEMENT_SETS.json" "$tmp/replay.json"
done
echo 'Matched both offline runs.'
