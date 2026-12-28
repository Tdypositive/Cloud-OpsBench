"""Fixed-prefix CDEA replay. No model, no answer labels or ASRS decisions."""
from collections import Counter
from hashlib import sha256
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

import replay_link_context as base
from cdea_event_delivery import advance, split_observations, render, TRIGGER
from cdea_node_probe import node_history, opportunity


def trial(case, rows, *, complete_joint=True):
    family, name = case
    directory = base.ROOT/"benchmark/boutique"/family/name
    registry = base.build_tool_registry(base.create_k8s_tools(str(directory),system="boutique",fault_category=family))
    events = []
    seen = set()
    waiting = set()
    def hook(engine, history, remaining, decision):
        ledger = engine.ledger
        start = len(engine.records)
        read = advance(engine,history,remaining,decision,complete_joint=complete_joint)
        if opportunity(ledger,registry):
            waiting.add(decision["mode"])
        for rec in engine.records[start:]:
            if rec.get("trigger")!=TRIGGER:
                continue
            assert rec["read"]["status"]=="read"
            e = rec["read"]["receipt"]
            ref = e["step"]
            assert ref<0 and e["args"]["name"] not in seen
            seen.add(e["args"]["name"])
            raw = ledger.raw(ref)
            automatic = [dict(ref=ref,tool=e["tool"],arguments=e["args"],observation=raw)]
            keep, views = split_observations(ledger,engine.records,automatic)
            if views:
                item, = views
                source = "".join(s["text"] for s in item["spans"])
                assert not keep and source.startswith("Events:") and raw.endswith(source)
            events.append(dict(step=len(history),mode=decision["mode"],status=node_history(raw,e["args"]["name"])["status"],
                               delivered=bool(views),raw=len(raw.encode()),view=len(render(views).encode()),
                               lines=len(views[0]["spans"]) if views else 0))
        return read
    baseline = base.replay(rows,registry,"boutique",True)
    with patch.object(base,"run_ordinary_acquisition",hook):
        treatment = base.replay(rows,registry,"boutique",True)
    if not events:
        assert treatment==baseline
    return dict(case=case,events=events,waiting=sorted(waiting),
                delta=len(treatment["reads"])-len(baseline["reads"]),steps=len(rows))


def reference():
    for family in ("scheduling","service","runtime","performance"):
        for path in sorted((base.ROOT/"golden-trajectory/boutique"/family).glob("*/path1.json")):
            yield [family,path.parent.name],json.loads(path.read_bytes())["diagnostic_trace"]


def historical(root):
    from archive_review_pairs import restore, collect, read
    restore(root,include=lambda p:p.name in {"model.jsonl","trace.json","result.json","plan.json",
                                            "reviews.json","submission_reviews.json","review.jsonl"})
    for rec in collect(root):
        history = read(root/rec["path"])["steps"][:rec["n"]-1]
        rows = [dict(tool_name=s["action_name"],args=s["action_input"],output=s["observation"],
                     error=s.get("error")) for s in history if s["action_type"]=="tool"]
        if rows:
            yield rec["case"],rows


def summarize(name, rows):
    counts = Counter(traces=len(rows))
    for r in rows:
        counts["triggered"]+=bool(r["events"])
        counts["waiting"]+=bool(r["waiting"])
        counts["extra_tools"]+=r["delta"]
        for e in r["events"]:
            counts[e["status"]]+=1
            counts[e["mode"]]+=1
            counts["visible"]+=e["delivered"]
            counts["early"]+=e["step"]<r["steps"]
            for k in ("raw","view","lines"):
                counts[k]+=e[k]
    print("PREFIX",name,json.dumps(counts,sort_keys=True),sha256(json.dumps(rows,sort_keys=True).encode()).hexdigest(),flush=True)


if __name__=="__main__":
    from adapters import engine
    with TemporaryDirectory() as temp, engine(base.ROOT):
        for label, stream in (("reference",reference()),("historical",historical(Path(temp)))):
            source=list(stream)
            assert (sum(case[0]=="scheduling" for case,_ in source)==164 if label=="reference" else len(source)==61)
            results = [trial(case,rows) for case,rows in source]
            if label=="historical":
                summarize("historical_defer",[trial(case,rows,complete_joint=False) for case,rows in source])
            summarize(label,results)
            for family in sorted({r["case"][0] for r in results}):
                summarize(label+"_"+family,[r for r in results if r["case"][0]==family])
