"""Install the hash-verified runtime source layout into an isolated workspace.

Only Python sources and rule/configuration JSON are shipped. No experiment
archive, trajectory, score, case authorization or historical output is read.
"""
import hashlib
import json
from pathlib import Path, PurePosixPath

SUPPORT = Path(__file__).resolve().parent / "support"


def sha(data):
    return hashlib.sha256(data).hexdigest()


def restore(destination, *, prefixes=(), include=None):
    destination = Path(destination).resolve()
    destination.mkdir(parents=True, exist_ok=True)
    manifest = json.loads((SUPPORT / "layout.json").read_text(encoding="utf-8"))
    if manifest.get("schema") != 1:
        raise ValueError("Invalid runtime source layout")
    count = 0
    for row in manifest["files"]:
        rel = PurePosixPath(row["original"])
        if prefixes and not any(rel.as_posix().startswith(prefix) for prefix in prefixes):
            continue
        if include is not None and not include(rel):
            continue
        if rel.is_absolute() or ".." in rel.parts or ":" in rel.parts[0]:
            raise ValueError("Invalid source layout path")
        if rel.suffix != ".py" and rel.name not in {"component_policy.json", "evidence_rules.json"}:
            raise ValueError("Non-source file in runtime layout")
        source = (SUPPORT / row["source"]).resolve()
        target = destination.joinpath(*rel.parts).resolve()
        if not source.is_relative_to(SUPPORT.resolve()) or not target.is_relative_to(destination):
            raise ValueError("Runtime source path escapes root")
        raw = source.read_bytes()
        if sha(raw) != row["sha256"]:
            raise ValueError("Runtime source checksum mismatch: " + rel.as_posix())
        target.parent.mkdir(parents=True, exist_ok=True)
        if target.exists() and target.read_bytes() != raw:
            raise FileExistsError("Runtime source collision: " + rel.as_posix())
        if not target.exists():
            target.write_bytes(raw)
        count += 1
    return count


def evidence_ledger(core, namespace):
    return core.EvidenceLedger(namespace)
