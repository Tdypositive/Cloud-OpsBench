"""Private offline archive of a development run, with a byte-level manifest.

Never upload the plaintext result to a public repository or public Actions
artifact. Raw observations and prompts can contain confidential information.
This module does not dispatch tools or contact a provider.
"""
import argparse
from hashlib import sha256
import json
import os
from pathlib import Path
import re
import zipfile

REQUIRED = ("result.json", "trace.json", "ledger.json", "reviews.json",
            "model.jsonl", "observations.json", "execution.json")
ROOT_REQUIRED = ("plan.json", "execution_events.jsonl", "provider_binding.json")
SECRET_ENV = ("RCA_API_KEY", "DASHSCOPE_API_KEY", "BAILIAN_API_KEY",
              "OPENAI_API_KEY", "GITHUB_TOKEN", "GH_TOKEN")


def read_json(path):
    return json.loads(path.read_text(encoding="utf-8"))


def journal_rows(path):
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()
            if line.strip()]


def pair_path(root, case, arm):
    if (not isinstance(case, str) or not re.fullmatch(r"boutique/[a-z_]+/[0-9]+", case)
            or not isinstance(arm, str) or not re.fullmatch(r"[a-z_]+", arm)):
        raise ValueError("Invalid planned assignment")
    return root / case / arm


def inspect(root):
    plan = read_json(root / "plan.json")
    expected = [(item["case"], arm) for item in plan["assignments"] for arm in item["arms"]]
    if not expected or len(expected) != len(set(expected)):
        raise ValueError("Empty or duplicate assignments")
    entries = []
    for case, arm in expected:
        path = pair_path(root, case, arm)
        missing = [name for name in REQUIRED if not (path / name).is_file()]
        row = {"case": case, "arm": arm, "missing": missing,
               "prompt_capture": "unverified", "request_count_matches": False}
        if not missing:
            result = read_json(path / "result.json")
            journal = journal_rows(path / "model.jsonl")
            row["request_count_matches"] = (
                type(result.get("model_calls")) is int
                and result["model_calls"] == len(journal)
                and [entry.get("round") for entry in journal] == list(range(1, len(journal)+1)))
            row["prompt_capture"] = (
                "verified" if all(isinstance(entry.get("prompt"), str)
                                  and sha256(entry["prompt"].encode()).hexdigest() == entry.get("prompt_sha256")
                                  for entry in journal) else "missing_or_mismatched")
            row["status"] = result.get("status")
        row["complete"] = not missing and row["request_count_matches"] and row["prompt_capture"] == "verified"
        entries.append(row)
    root_missing = [name for name in ROOT_REQUIRED if not (root / name).is_file()]
    return {"scope": "raw_development_run_files_not_provider_internal_reasoning",
            "planned": len(entries), "complete": sum(row["complete"] for row in entries),
            "root_missing": root_missing, "assignments": entries,
            "all_complete": not root_missing and all(row["complete"] for row in entries)}


def create_archive(root, destination, *, allow_partial=False):
    root, destination = Path(root).resolve(), Path(destination).absolute()
    parent = destination.parent.resolve()
    destination = parent / destination.name
    if destination.is_relative_to(root) or any((p / ".git").exists() for p in (parent, *parent.parents)):
        raise ValueError("Archive destination must be outside the run and Git worktree")
    if not parent.is_dir():
        raise ValueError("Create a private archive directory first")
    if os.name == "posix" and parent.stat().st_mode & 0o077:
        raise ValueError("Archive directory must have mode 0700 (or stricter)")
    if destination.exists() or destination.is_symlink():
        raise FileExistsError("Archive already exists")
    # Reject rather than dereference symlinks, unknown files, or non-regular data.
    files = []
    for path in sorted(root.rglob("*")):
        if path.is_symlink():
            raise ValueError("Symlink in experiment output")
        if path.is_dir():
            continue
        if not path.is_file() or path.suffix not in {".json", ".jsonl"}:
            raise ValueError("Unexpected experiment output file type")
        files.append(path)
    coverage = inspect(root)
    if not coverage["all_complete"] and not allow_partial:
        raise ValueError("Incomplete raw capture; use --allow-partial only to preserve an explicitly incomplete archive")
    secrets = [value.encode() for key in SECRET_ENV if (value := os.environ.get(key))]
    manifest = {"schema": 1, "coverage": coverage, "files": []}
    fd = os.open(destination, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    try:
        with os.fdopen(fd, "wb") as stream, zipfile.ZipFile(stream, "w", compression=zipfile.ZIP_DEFLATED) as z:
            for path in files:
                raw = path.read_bytes()
                if any(secret in raw for secret in secrets):
                    raise ValueError("Known credential present in experiment output; archive refused")
                rel = "runs/" + path.relative_to(root).as_posix()
                z.writestr(rel, raw)
                manifest["files"].append({"path": rel, "bytes": len(raw), "sha256": sha256(raw).hexdigest()})
            z.writestr("manifest.json", json.dumps(manifest, ensure_ascii=False, indent=2, sort_keys=True))
        verify_archive(destination)
    except BaseException:
        destination.unlink(missing_ok=True)
        raise
    return manifest


def verify_archive(path):
    with zipfile.ZipFile(path) as z:
        manifest = json.loads(z.read("manifest.json"))
        entries = manifest["files"]
        names = [item["path"] for item in entries]
        if (len(names) != len(set(names)) or len(z.namelist()) != len(set(z.namelist()))
                or set(z.namelist()) != set(names) | {"manifest.json"}):
            raise ValueError("Archive inventory mismatch")
        for item in entries:
            name = item["path"]
            if not name.startswith("runs/") or ".." in Path(name).parts:
                raise ValueError("Unsafe archive member")
            raw = z.read(name)
            if len(raw) != item["bytes"] or sha256(raw).hexdigest() != item["sha256"]:
                raise ValueError("Archive byte verification failed")
        return manifest


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--runs", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--allow-partial", action="store_true")
    args = parser.parse_args()
    manifest = create_archive(args.runs, args.output, allow_partial=args.allow_partial)
    print(json.dumps({key: manifest["coverage"][key] for key in ("planned", "complete", "all_complete")}))
    print("archive_sha256=" + sha256(args.output.read_bytes()).hexdigest())


if __name__ == "__main__":
    main()
