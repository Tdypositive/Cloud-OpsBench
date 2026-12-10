"""Back up the dated Actions artifact inventory to a user-controlled disk.

No deletion, no decryption, no secrets in output. Requires Python 3 and
authenticated GitHub CLI (gh auth login). ZIPs remain intact.
"""
import argparse
import csv
import hashlib
import json
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
from datetime import datetime, timezone

REPO = "Tdypositive/Cloud-OpsBench"
DEFAULT_INVENTORY = Path(__file__).with_name("artifact_inventory_2026-12-10.csv")

def sha256_file(path):
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()

def expected_digest(row):
    digest = row["github_zip_digest"]
    if not re.fullmatch(r"sha256:[0-9a-f]{64}", digest):
        raise ValueError("Missing or unsupported GitHub SHA-256 digest")
    return digest.split(":", 1)[1]

def artifact_filename(row):
    if not row["artifact_id"].isdigit():
        raise ValueError("Invalid artifact ID")
    safe = re.sub(r"[^A-Za-z0-9._-]+", "_", row["name"])[:100]
    return row["artifact_id"] + "-" + safe + ".zip"

def verify(path, row):
    return path.is_file() and sha256_file(path) == expected_digest(row)

def backup_one(dest, row, *, downloader=None):
    target = dest / artifact_filename(row)
    if target.exists():
        if verify(target, row):
            return "already_verified", target
        raise ValueError("Existing file digest mismatch; left unchanged")
    if downloader is None:
        def downloader(path):
            with path.open("wb") as f:
                subprocess.run(["gh", "api", "--method", "GET",
                    f"repos/{REPO}/actions/artifacts/{row['artifact_id']}/zip"],
                    stdout=f, stderr=subprocess.PIPE, check=True)
    with tempfile.TemporaryDirectory(prefix=".artifact-", dir=dest) as tmp:
        path = Path(tmp) / "download.zip"
        downloader(path)
        if not verify(path, row):
            raise ValueError("Downloaded ZIP digest mismatch; not saved")
        # Exclusive creation prevents replacement of existing data.
        with target.open("xb") as out, path.open("rb") as inp:
            shutil.copyfileobj(inp, out)
        if not verify(target, row):
            raise ValueError("Saved ZIP failed integrity check; investigate")
    return "downloaded_verified", target

def load_inventory(path):
    with path.open(encoding="utf-8", newline="") as f:
        rows = list(csv.DictReader(f))
    ids = [r["artifact_id"] for r in rows]
    if len(ids) != len(set(ids)) or not rows:
        raise ValueError("Empty inventory or duplicate artifact IDs")
    for row in rows:
        artifact_filename(row)
        expected_digest(row)
    return sorted(rows, key=lambda r: (r["expires_at"], int(r["artifact_id"])))

def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--inventory", type=Path, default=DEFAULT_INVENTORY)
    p.add_argument("--destination", required=True, type=Path)
    p.add_argument("--run-id", action="append", default=[],
                   help="Optional workflow run filter; default backs up all rows")
    p.add_argument("--verify-only", action="store_true")
    p.add_argument("--dry-run", action="store_true")
    a = p.parse_args()
    rows = load_inventory(a.inventory)
    if a.run_id:
        rows = [r for r in rows if r["workflow_run_id"] in a.run_id]
    if not rows:
        p.error("No artifacts match")
    print(f"Selected {len(rows)} ZIPs, {sum(int(r['size_in_bytes']) for r in rows):,} bytes; earliest expiry first.")
    if a.dry_run:
        return
    dest = a.destination.resolve()
    dest.mkdir(parents=True, exist_ok=True)
    if not a.verify_only:
        subprocess.run(["gh", "auth", "status"], stdout=subprocess.DEVNULL,
                       stderr=subprocess.DEVNULL, check=True)
    errors = 0
    # Lock prevents concurrent backup processes sharing the same destination.
    lock = dest / ".backup.lock"
    with lock.open("x") as f:
        f.write("Remove only after confirming no backup is running.\n")
    try:
        receipt = dest / "backup_receipts.jsonl"
        for i, row in enumerate(rows, 1):
            target = dest / artifact_filename(row)
            try:
                if a.verify_only:
                    if not verify(target, row):
                        raise ValueError("Missing or mismatched local ZIP")
                    status = "already_verified"
                else:
                    status, target = backup_one(dest, row)
                record = {"status": status, "artifact_id": row["artifact_id"],
                    "workflow_run_id": row["workflow_run_id"],
                    "file": target.name, "sha256": expected_digest(row),
                    "bytes": target.stat().st_size}
            except (OSError, ValueError, subprocess.CalledProcessError) as exc:
                errors += 1
                record = {"status": "not_verified", "artifact_id": row["artifact_id"],
                    "error_type": type(exc).__name__}
            record["checked_at"] = datetime.now(timezone.utc).isoformat()
            with receipt.open("a", encoding="utf-8") as f:
                f.write(json.dumps(record, ensure_ascii=False, sort_keys=True) + "\n")
            print(f"{i}/{len(rows)} {row['artifact_id']} {record['status']}", flush=True)
        inventory_copy = dest / ("inventory-" + sha256_file(a.inventory) + ".csv")
        if not inventory_copy.exists():
            with inventory_copy.open("xb") as out, a.inventory.open("rb") as inp:
                shutil.copyfileobj(inp, out)
        elif sha256_file(inventory_copy) != sha256_file(a.inventory):
            raise ValueError("Existing inventory copy differs")
    finally:
        lock.unlink()
    print(f"Verified {len(rows)-errors}/{len(rows)}; unresolved {errors}. No remote data changed.")
    if errors:
        sys.exit(1)

if __name__ == "__main__":
    main()
