"""Export observed archive sources to a new staging directory for review.

This is an offline source recovery utility, not a runtime loader. Preserve
original paths and bytes; do not replace the frozen archive or change imports.
"""
import argparse
import csv
import json
from pathlib import Path, PurePosixPath

from ledger import PILOTS, restore, sha

INDEX = Path(__file__).resolve().with_name("observed_archive_sources.json")


def export(output, *, selection=INDEX):
    document = json.loads(selection.read_text(encoding="utf-8"))
    if document.get("schema") != "observed-runtime-sources-v1":
        raise ValueError("unsupported source selection schema")
    with (PILOTS / "manifest.csv").open(encoding="utf-8", newline="") as stream:
        manifest = {row["original"]: row["sha256"] for row in csv.DictReader(stream)}
    expected = {}
    for row in document["sources"]:
        relative = PurePosixPath(row["path"])
        key = relative.as_posix()
        if (relative.is_absolute() or ".." in relative.parts or relative.suffix != ".py"
                or key in expected or not row["sha256"]
                or manifest.get(key) != row["sha256"]):
            raise ValueError("invalid or mismatched source selection: " + key)
        expected[key] = row["sha256"]
    if not expected:
        raise ValueError("empty source selection")
    output = Path(output).resolve()
    output.mkdir(parents=True, exist_ok=False)
    recovered = restore(output, include=lambda path: path.as_posix() in expected)
    actual = {p.relative_to(output).as_posix(): sha(p.read_bytes())
              for p in output.rglob("*.py")}
    if recovered != len(expected) or actual != expected:
        raise ValueError("source recovery mismatch")
    return {"status": "verified", "sources": len(actual),
            "unique_sha256": len(set(actual.values())), "scope": document["scope"]}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    print(json.dumps(export(args.out), ensure_ascii=False))
