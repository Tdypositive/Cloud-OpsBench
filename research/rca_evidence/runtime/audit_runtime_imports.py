"""Record actual repository module origins during the frozen replay.

No live model calls, cluster operations, or changes to the replay strategy.
Observed modules are a migration lower bound, not a complete dependency graph.
"""
import argparse
import csv
from contextlib import contextmanager
import hashlib
import json
from pathlib import Path
import sys
from unittest.mock import patch

from adapters import REPO, STUDY, HERE
from ledger import PILOTS


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def origin(path, data_root, runtime_dir, study):
    path = Path(path).resolve()
    for label, root in (("runtime", runtime_dir),
                        ("official", data_root / "agents"),
                        ("research_other", runtime_dir.parent)):
        if path.is_relative_to(root):
            return label, path.relative_to(root).as_posix()
    # All restored modules live below the runtime workspace, including
    # cloudopsbench_path_audit, not only the named pilot study directory.
    for ancestor in path.parents:
        if ancestor.name.startswith("rca-v31-runtime-"):
            return "archive", path.relative_to(ancestor).as_posix()
    return None


def collect(modules, data_root, manifest, search_paths, *, runtime_dir=HERE, study=STUDY):
    rows = []
    for name, module in sorted(modules.items()):
        source = getattr(module, "__file__", None)
        if not source or not source.endswith(".py"):
            continue
        path = Path(source).resolve()
        classified = origin(path, data_root, runtime_dir, study)
        if classified is None or not path.is_file():
            continue
        kind, relative = classified
        item = {"module": name, "source": kind, "path": relative,
                "loaded_sha256": digest(path)}
        if kind == "archive":
            item["manifest_sha256"] = manifest.get(relative)
            item["matches_archived_bytes"] = item["loaded_sha256"] == item["manifest_sha256"]
        if "." not in name:
            alternatives = set()
            for entry in search_paths:
                for candidate in (Path(entry) / (name + ".py"),
                                  Path(entry) / name / "__init__.py"):
                    if candidate.is_file() and candidate.resolve() != path:
                        other = origin(candidate, data_root, runtime_dir, study)
                        if other:
                            alternatives.add(other)
            item["other_visible_candidates"] = [
                {"source": kind, "path": relative} for kind, relative in sorted(alternatives)]
        rows.append(item)
    return rows


def audit(data_root):
    import smoke_test
    data_root = Path(data_root).resolve()
    with (PILOTS / "manifest.csv").open(encoding="utf-8", newline="") as stream:
        manifest = {row["original"]: row["sha256"] for row in csv.DictReader(stream)}
    report = {"scope": "frozen replay only", "status": "not_started", "phases": {}}
    original = smoke_test.engine

    @contextmanager
    def traced_engine(root):
        with original(root) as runtime:
            report["phases"]["initialized"] = collect(sys.modules, data_root, manifest, sys.path)
            try:
                yield runtime
            finally:
                report["phases"]["after_replay"] = collect(sys.modules, data_root, manifest, sys.path)
                from generalization_audit import audit_restored
                restored = audit_restored(sys.modules)
                report["restored_generalization_audit"] = restored
                print(json.dumps({"restored_generalization_audit":restored},ensure_ascii=False))

    try:
        with patch.object(smoke_test, "engine", traced_engine):
            smoke_test.main(data_root)
        report["status"] = "passed"
    except Exception as exc:
        report["status"] = "failed"
        report["error_type"] = type(exc).__name__
        print(json.dumps(report, ensure_ascii=False, indent=2))
        raise
    return report


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--data-root", type=Path, default=REPO)
    args = parser.parse_args()
    print(json.dumps(audit(args.data_root), ensure_ascii=False, indent=2))
