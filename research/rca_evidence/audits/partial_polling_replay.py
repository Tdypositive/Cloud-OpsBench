"""Fixed archived observations, no new model responses, actions or causal claims."""
from collections import Counter
import csv
import hashlib
import json
import tarfile
from types import SimpleNamespace
from unittest.mock import patch

from replay_link_context import ROOT, OnlineLedger, record
from source_polling import polling_context


def archived():
    base = ROOT/"research/rca_evidence/pilots"
    seen = set()
    with tarfile.open(base/"evidence/archive.tar.xz") as archive, (base/"manifest.csv").open() as f:
        for entry in csv.DictReader(f):
            sha = entry["sha256"]
            if not entry["original"].endswith("/trace.json") or sha in seen:
                continue
            seen.add(sha)
            data = archive.extractfile("objects/"+sha).read()
            assert hashlib.sha256(data).hexdigest() == sha
            trace = json.loads(data)
            if isinstance(trace,dict) and isinstance(trace.get("steps"),list):
                yield trace


def replay(steps):
    ledger = OnlineLedger("boutique")
    acquisition = SimpleNamespace(registry={},tools=SimpleNamespace(remaining=200))
    views = []
    for r in steps:
        if r["action_type"] != "tool":
            continue
        ledger.append(record(r["step_id"],r["action_name"],r["action_input"],r["observation"],r["error"]))
        ledger.update_semantics([])
        views.append(ledger.project(acquisition,200,[]))
    return views,ledger.state["V"]


def main():
    counts = Counter()
    for trace in archived():
        counts["traces"] += 1
        steps = trace["steps"]
        files = [dict(path=r["action_input"]["file_path"],text=r["observation"],ref=r["step_id"])
                 for r in steps if isinstance(r,dict) and r.get("action_name")=="GetSourceCode"
                 and not r.get("error") and isinstance(r.get("observation"),str)]
        if not files:
            continue
        counts["with_sources"] += 1
        if not polling_context(files):
            continue
        counts["with_cue"] += 1
        if trace.get("system_name")!="boutique":
            counts["other_system"] += 1
            continue
        # Replay the prior implementation from the parent checkout.
        from prior_contrast import contrast_updates
        with patch("cdea_source_effect_contrast.contrast_updates",contrast_updates):
            old,old_v = replay(steps)
        new,new_v = replay(steps)
        assert old_v==new_v
        changed = [b for a,b in zip(old,new,strict=True) if a!=b]
        assert all("partial_listing_not_execution_or_exclusion" in b for b in changed)
        counts["changed_views"] += len(changed)
        counts["changed_traces"] += bool(changed)
        ranking = trace["final_answer"]["top_3_predictions"]
        rank = next((i for i,p in enumerate(ranking,1) if p["root_cause"]=="code_busy_loop"),0)
        counts["historical_rank_"+str(rank)+"_changed_"+str(bool(changed))] += 1
    print("TOTAL",json.dumps(counts,sort_keys=True))
    assert counts["with_cue"] and counts["changed_views"]


if __name__ == "__main__":
    main()
