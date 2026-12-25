"""Offline first-draft lineage across recorded development histories, before any new intervention."""
from collections import Counter, defaultdict
from contextlib import redirect_stdout
from io import StringIO
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import csv
import json
import sys

from adapters import REPO, engine
from archive_review_pairs import collect, read, journal, identity
from blind_event_coverage import key
from blind_node_review import dump, digest
from blind_three_lineage import kind
from branch_ledger import need
from knowledge_path_audit import histories, restore
from score_frozen_gates import locate, verify
import review_candidate_gap as gap

HOME = Path(__file__).resolve().parents[1]


def stage(root):
    restore(root, include=lambda p:p.name in {"model.jsonl","trace.json","result.json","plan.json",
                                              "reviews.json","submission_reviews.json","review.jsonl"})
    with (HOME/"exposure_inventory.csv").open() as f:
        dev = {r["id"] for r in csv.DictReader(f) if r["role"]=="development" and r["system"]=="boutique"}
    flow, index = Counter(), {}

    def add(path, case, n, draft, source):
        if not case or key(case) not in dev:
            flow["unlinked_or_outside"] += 1
            return
        if not draft:
            flow["no_draft"] += 1
            return
        rid = journal(path.with_name("model.jsonl"))[n-1]["response_id"]
        if rid in index:
            old = index[rid]
            need(old[1] == case and old[2] == n and old[3] == draft, "Inconsistent draft binding")
            flow["duplicate"] += 1
            return
        binding = verify(path, case)
        flow[binding] += 1
        if binding == "query_mismatch":
            return
        index[rid] = (path, case, n, draft, source, binding)

    for rec in collect(root):
        flow["review"] += 1
        add(root/rec["path"], tuple(rec["case"]), rec["n"], rec["draft"], rec["kind"])
    stats = Counter()
    for path, ns, steps in histories(root, stats, include_path=True):
        flow["aligned"] += 1
        n = next((i for i,s in enumerate(steps,1) if s["action_type"]=="submit"), None)
        draft = (steps[n-1].get("action_input") or {}).get("top_3_predictions") if n else None
        add(path, locate(path), n, draft, "aligned")
    need(stats["traces"]==112 and flow["review"]==61, "Historical archive changed")
    flow["unique"] = len(index)
    return flow, list(index.values())


def snapshot(rows):
    out = []
    for c, info in rows:
        cause, _, obj = c.identity.partition("@")
        out.append(dict(fault_object=obj, root_cause=cause,
                        flags=[c.conditions[x].value for x in "BMLX"]))
    return out


def replay(record, rt, rules):
    path, case, n, draft, source, binding = record
    trace, calls = read(path), journal(path.with_name("model.jsonl"))
    steps = trace["steps"]
    need(all(s["raw_model_output"]==r["text"] for s,r in zip(steps[:n],calls[:n],strict=True)),
         "Unbound draft prefix")
    ledger = gap.OnlineLedger(trace["metadata"]["namespace"], rt.component, rules)
    timeline = []
    for step in steps[:n-1]:
        if step["action_type"] != "tool":
            continue
        ledger.append(SimpleNamespace(**step))
        e = ledger.entries[-1]
        timeline.append(dict(tool=e["tool"], resource=e["args"].get("resource_type"), status=e["status"],
                             pool=snapshot(gap.candidate_view(ledger, []))))
    evaluated = snapshot(gap.candidate_view(ledger, draft))
    need([identity(x) for x in evaluated[:len(draft)]]==list(map(identity,draft)), "Draft changed")
    end = (trace.get("final_answer") or {}).get("top_3_predictions")
    accepted = end[0] if end and trace.get("decision")=="accept" else None
    return dict(case=case, source=source, binding=binding, timeline=timeline,
                draft=evaluated[:len(draft)], final=accepted, actions=[s["action_type"] for s in steps],
                later_tools=sum(s["action_type"]=="tool" for s in steps[n:]), model_calls=len(calls))


def bm(p):
    return p["flags"][:2]==["supported","supported"]


def describe(r, grade):
    draft = r["draft"]
    lead = draft[0]
    ca = lambda p: bool(grade(p)["CA"])
    fa = lambda p: bool(grade(p)["FA"])
    hit = lambda p: bool(grade(p)["JRA"])
    scope = "right" if hit(lead) else "mechanism_only_wrong" if ca(lead) else "object_only_wrong" if fa(lead) else "both_wrong"
    last = r["timeline"][-1]["pool"] if r["timeline"] else []
    points = []
    for i,t in enumerate(r["timeline"],1):
        pool = t["pool"]
        points.append(dict(n=i, tool=t["tool"], resource=t["resource"], status=t["status"],
                           object=any(map(ca,pool)), joint=any(map(hit,pool)),
                           bm_joint=any(hit(p) and bm(p) for p in pool)))
    final = r["final"]
    fields = dict(n=1, lead_bm=bm(lead), draft_object=any(map(ca,draft)), draft_joint=any(map(hit,draft)),
                  pool_object=any(map(ca,last)), pool_joint=any(map(hit,last)),
                  pool_bm_object=any(ca(p) and bm(p) for p in last),
                  pool_bm_joint=any(hit(p) and bm(p) for p in last),
                  union_object=any(map(ca,draft+last)), union_joint=any(map(hit,draft+last)),
                  union_bm_joint=any(hit(p) and bm(p) for p in draft+last),
                  ever_joint=any(t["joint"] for t in points), accepted=bool(final),
                  end_object=bool(final and ca(final)), end_joint=bool(final and hit(final)),
                  changed_object=bool(final and final["fault_object"]!=lead["fault_object"]),
                  end_wrong_object=bool(final and not ca(final)))
    detail = dict(source=r["source"],binding=r["binding"],profile=scope, actions=r["actions"],
                  steps=points, calls=r["model_calls"], later_tools=r["later_tools"],
                  draft=[dict(kind=kind(p["fault_object"]), object=ca(p), mechanism=fa(p), flags=p["flags"]) for p in draft],
                  final=None if not final else dict(kind=kind(final["fault_object"]), object=ca(final), mechanism=fa(final)))
    return scope, fields, detail


def main():
    with TemporaryDirectory() as d, redirect_stdout(StringIO()):
        flow, records = stage(Path(d))
        with engine(REPO) as rt:
            rules = rt.component.load_rules()
            rows = [replay(r, rt, rules) for r in records]
        commitment = digest(dump(rows))
    print("AUDIT71 flow", dump(dict(flow, commitment=commitment)), flush=True)
    sys.path.insert(0, str(REPO/"agents/cloudops_skill_agent"))
    from evaluation import load_ground_truth, prediction_scores
    counts, cases = defaultdict(Counter), defaultdict(set)
    detail = []
    for r in rows:
        case = r["case"]
        label = load_ground_truth(REPO/"process-label/boutique"/case[0],case[1])
        need(label.get("fault_object") and label.get("root_cause"), "Label missing")
        group, fields, trace = describe(r, lambda p: prediction_scores([p],label))
        tags = ["all",group,"binding_"+r["binding"],"source_"+r["source"]]
        if group in ("object_only_wrong","both_wrong"):
            tags.extend(["object_wrong","object_wrong_"+r["binding"]])
            detail.append(trace)
        else:
            tags.append("object_right")
            if fields["end_wrong_object"]:
                detail.append(trace)
        for tag in tags:
            cases[tag].add(case)
            counts[tag].update({k:int(v) for k,v in fields.items()})
    for tag,c in counts.items():
        c["cases"] = len(cases[tag])
        print("AUDIT71",tag,dump(c))
    for i,t in enumerate(detail,1):
        print("AUDIT71 trace"+str(i),dump(t))


if __name__=="__main__":
    main()
