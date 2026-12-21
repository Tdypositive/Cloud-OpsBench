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


def historical_use():
    # Reuse only the already aligned development archive. No new snapshot content.
    from tempfile import TemporaryDirectory
    from knowledge_path_audit import histories, restore
    from score_frozen_gates import locate
    used = Counter()
    with TemporaryDirectory() as tmp:
        root = Path(tmp)
        restore(root, include=lambda p: p.name in {"trace.json","model.jsonl","plan.json"})
        for path, _, _ in histories(root, Counter(), include_path=True):
            case = locate(path)
            if case is not None:
                used["boutique/"+"/".join(case)] += 1
    assert sum(used.values()) == 107 and len(used) == 81
    return used


def inventory():
    used = historical_use()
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
        n = used.pop(path, None)
        rows.append(dict(id=sha256(path.encode()).hexdigest()[:20], system=system,
                         tree=oid, role="development" if dev else "quarantine",
                         evidence="routing_replay_14f7196" if n else "system_designation_and_prior_inventory",
                         cluster=None, aligned_replays=n, influenced_design=None,
                         independent=False, review="pending"))
    print("INDEX systems", json.dumps(counts, sort_keys=True))
    assert not used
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
    if sys.argv[1:] == ["--verify"]:
        saved = Path(__file__).resolve().parents[1]/"exposure_inventory.csv"
        lines = ["id,system,tree,role,aligned_replays"]
        for r in data["rows"]:
            lines.append(",".join([r["id"], r["system"], r["tree"], r["role"],
                                   str(r["aligned_replays"] or "?")]))
        assert saved.read_text() == "\n".join(lines)+"\n"
        print("INDEX verified",len(lines)-1)
    elif sys.argv[1:] == ["--index"]:
        print("INDEX version", data["benchmark_tree"])
        for row in data["rows"]:
            print("CASEMETA",row["id"],row["system"],row["tree"],row["role"],row["aligned_replays"] or "?")
    elif len(sys.argv) == 2:
        with Path(sys.argv[1]).open("x") as f:
            f.write(payload)
