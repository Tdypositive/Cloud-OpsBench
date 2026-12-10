# Experiment archive retention and backup policy

Snapshot: 2026-12-10, repository Tdypositive/Cloud-OpsBench.

- 809 listed active artifacts, 297,836,963 bytes, all 809 with a GitHub ZIP SHA-256 digest.
- Earliest expiry: 2026-12-14 17:27:12 UTC.
- The dated CSV is an inventory, not a backup. Every row starts as not_verified.
- Preserve all historical artifacts; never delete or replace experiment material automatically.
- Frozen experiment revisions, historical scores, existing workflows and authorization markers remain untouched.

## Local backup (Windows PowerShell, Python 3 and GitHub CLI required)

Authenticate using `gh auth login`, then obtain the archive-management branch:

    git clone --single-branch --branch research/rca-archive-management https://github.com/Tdypositive/Cloud-OpsBench.git Cloud-OpsBench-archive
    cd Cloud-OpsBench-archive
    py research/rca_evidence/archive/backup_artifacts.py --destination "D:\RCA-Experiment-Backup"

Choose an existing drive and a destination under your control. The utility downloads in expiry order, verifies each ZIP against GitHub's recorded SHA-256 digest, skips already verified ZIPs, records per-artifact receipts and never replaces mismatched files. If a failure occurs, resolve it and run again. To check a backup without contacting GitHub:

    py research/rca_evidence/archive/backup_artifacts.py --destination "D:\RCA-Experiment-Backup" --verify-only

Keep an independent second copy of the directory and securely retain the original archive passphrase separately. GitHub CLI must have access to the repository's artifact downloads. An expired or inaccessible artifact cannot be recovered by this utility. The script does not decrypt archives or copy any API credentials. Do not publish private plaintext.

## New workflow retention policy

Use `retention-days: 90` for paid experiment original encrypted traces, official and supplementary results, independent blinded review material, mapping archives, and the frozen experiment plan/authorization evidence. Use 7 days only for reproducible ordinary CI fixtures and transient test reports; use 30-90 days for historical replay/audit evidence needed for thesis reproducibility. Always keep a separately verified durable copy. These are prospective template defaults, subject to the repository's configured retention ceiling.

GitHub does not extend the expiry of existing artifacts merely by changing a retention setting. Do not edit a previously frozen or authorized workflow in place. Apply the new retention policy when creating the next authorized experiment or continuation workflow. The local backup is still necessary even for 90-day retention.

## Reproducibility

For each experiment retain: frozen revision, plan ID, run IDs, original and supplementary scores, encrypted raw requests/responses and observation receipts, blind-review packets and mapping, execution failures, archive digest, original retention deadline, and local backup receipt. For all existing 809 records, the inventory supplies the run ID, head SHA, size, dates, digest and initial backup status. Future snapshots should be separately dated and must not overwrite the earlier one.
