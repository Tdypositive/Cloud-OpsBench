# Raw development experiment retention

The repository is public. Do not commit plaintext Agent traces, prompts, raw
observations, model outputs, or keys to this repository or upload them as
plaintext public Actions artifacts. Sixth-round historical raw files were not
retained; this tool does not recover them.

For a future authorized run on a trusted machine, use a private output
directory outside the Git worktree, set RCA_CAPTURE_MODEL_PROMPTS=1 before
run_development.py run, and archive the completed output before cleanup:

    umask 077
    mkdir -p "$HOME/rca-private/archives"
    chmod 700 "$HOME/rca-private" "$HOME/rca-private/archives"
    export RCA_CAPTURE_MODEL_PROMPTS=1
    # Execute the previously approved frozen plan using the native runner.
    python research/rca_evidence/runtime/experiment_archive.py --runs "$HOME/rca-private/runs" --output "$HOME/rca-private/archives/pilot.zip"

The archive preserves bytes of JSON/JSONL runtime files with a SHA-256 manifest;
it verifies prompt hashes, journal request counts and required per-assignment
files. Partial captures are explicitly labelled and require --allow-partial.
Known environment credential values cause refusal; this is not comprehensive
secret detection. The output remains sensitive. Use access-controlled,
encrypted storage and an independent backup. Raw prompts are opt-in and the
journal otherwise retains the historical schema. This does not record hidden
provider reasoning, guarantee identical model output, or change stopping,
ranking, provider requests, the Agent, benchmark, or official scoring.

For a future hosted run, provision private artifact storage or recipient-key
encryption **before** any paid execution. Do not change an old paid workflow to
trigger a rerun. Offline verification is not a paid experiment.
