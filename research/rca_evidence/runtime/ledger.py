"""Restore hashed pilot evidence and instantiate the validated online ledger."""

import csv
import hashlib
from pathlib import Path, PurePosixPath
import tarfile


PILOTS = Path(__file__).resolve().parents[1] / "pilots"


def sha(data):
    return hashlib.sha256(data).hexdigest()


def restore(destination, *, prefixes=(), include=None):
    destination = Path(destination).resolve()
    destination.mkdir(parents=True, exist_ok=True)
    targets = {}
    with (PILOTS / "manifest.csv").open(encoding="utf-8", newline="") as index:
        for row in csv.DictReader(index):
            source = row["original"]
            if not row["sha256"] or (prefixes and not any(source.startswith(prefix) for prefix in prefixes)):
                continue
            relative = PurePosixPath(source)
            if include and not include(relative):
                continue
            if relative.is_absolute() or ".." in relative.parts or ":" in relative.parts[0]:
                raise ValueError(f"Invalid archive destination: {source}")
            target = destination.joinpath(*relative.parts).resolve()
            if not target.is_relative_to(destination):
                raise ValueError(f"Archive entry escapes restore directory: {source}")
            targets.setdefault(f"objects/{row['sha256']}", []).append((target, row["sha256"]))
    count = 0
    with tarfile.open(PILOTS / "evidence/archive.tar.xz", "r|xz") as archive:
        for member in archive:
            if member.name not in targets:
                continue
            if not member.isfile():
                raise ValueError(f"Unexpected archive member: {member.name}")
            with archive.extractfile(member) as stream:
                data = stream.read()
            actual = sha(data)
            for target, expected in targets.pop(member.name):
                if actual != expected:
                    raise ValueError(f"Checksum mismatch: {target}")
                target.parent.mkdir(parents=True, exist_ok=True)
                if target.is_file():
                    if target.read_bytes() != data:
                        raise FileExistsError(f"Restore would overwrite an edited file: {target}")
                else:
                    with target.open("xb") as stream:
                        stream.write(data)
                count += 1
    if targets:
        raise ValueError("Indexed objects missing from the archive")
    return count


def evidence_ledger(core, namespace):
    return core.EvidenceLedger(namespace)
