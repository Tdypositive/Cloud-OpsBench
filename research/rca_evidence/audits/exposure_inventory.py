"""Build an administrative inventory from Git tree names and object IDs only."""
from collections import Counter
from hashlib import sha256
import json
from pathlib import Path
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[3]


def git(*args):
    return subprocess.check_output(["git", *args], cwd=ROOT).decode().strip()


def inventory():
    version = git("rev-parse", "HEAD:benchmark")
    paths = git("ls-tree", "-rd", "--format=%(objectname)%x09%(path)", version)
    rows = []
    counts = Counter()
    for line in paths.splitlines():
        oid, path = line.split("\t", 1)
        parts = path.split("/")
        if len(parts) != 3 or not parts[-1].isdigit():
            continue
        system = parts[0]
        dev = system == "boutique"
        counts[system] += 1
        rows.append(dict(id=sha256(path.encode()).hexdigest()[:20], system=system,
                         tree=oid, role="development" if dev else "quarantine",
                         evidence="system_designation_and_prior_inventory",
                         cluster=None, individual_use=None, influenced_design=None,
                         independent=False, review="pending"))
    print("INDEX systems", json.dumps(counts, sort_keys=True))
    assert len(rows) == len({r["id"] for r in rows}) == 754
    assert counts["boutique"] == 550 and len(counts) == 2
    return dict(benchmark_tree=version, basis="GENERALIZATION_PROTOCOL.md",
                assignment="system-level only; exact directory equality is not a source cluster",
                rows=sorted(rows, key=lambda r: r["id"]))


if __name__ == "__main__":
    data = inventory()
    payload = json.dumps(data, sort_keys=True, separators=(",", ":")) + "\n"
    print("INDEX sha256", sha256(payload.encode()).hexdigest())
    print("INDEX unique_trees", len({r["tree"] for r in data["rows"]}))
    if len(sys.argv) == 2:
        with Path(sys.argv[1]).open("x") as f:
            f.write(payload)
