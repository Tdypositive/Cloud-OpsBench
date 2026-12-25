"""Post-replay object mentions and same-case comparisons. No label enters the planner."""
from collections import Counter
from contextlib import redirect_stdout
from io import StringIO
from tempfile import TemporaryDirectory
from pathlib import Path
import re
import sys

from object_trajectory import stage, replay, describe, kind, read, engine, REPO, digest, dump, need
import asrs_snapshot as validators
from asrs_code_defect import CAUSES as CODE
from asrs_component_effect import NODE_COMPONENTS


def family(cause):
    for label, group in (("node_service", NODE_COMPONENTS), ("code", CODE),
                         ("creation", validators.CREATION_CAUSES), ("scheduling", validators.SCHEDULING_CAUSES),
                         ("service", validators.SERVICE_CAUSES), ("runtime", validators.RUNTIME_CAUSES),
                         ("startup", validators.STARTUP_CAUSES), ("performance", validators.PERFORMANCE_CAUSES)):
        if cause in group:
            return label
    return "other"


def mentions(text, obj):
    name = obj.partition("/")[2]
    return bool(name and re.search(r"(?<![\w.-])"+re.escape(name)+r"(?![\w.-])",text or ""))


def target(args, obj):
    name = obj.partition("/")[2]
    if not name:
        return False
    if kind(obj) == "node":
        return args.get("node_name")==name or (args.get("resource_type") in ("nodes","node")
                                                 and args.get("name")==name)
    if kind(obj) == "app":
        return args.get("app_name")==name or args.get("label_selector")=="app="+name
    if kind(obj) == "namespace":
        return args.get("resource_type") in ("namespaces","namespace") and args.get("name")==name
    return False


def locations(record, row, obj):
    path, _, n, *_ = record
    trace = read(path)
    tools = [s for s in trace["steps"][:n-1] if s["action_type"]=="tool"]
    sources, directed = [], []
    for i,(t, v) in enumerate(zip(tools,row["timeline"],strict=True),1):
        if v["status"]=="observed" and mentions(t["observation"],obj):
            sources.append(i)
        if target(t.get("action_input") or {},obj):
            directed.append(i)
    return dict(kind=kind(obj), question=mentions(trace["question"],obj),
                mentions=sources, direct=directed, typed=bool(obj.partition("/")[2]))


def path_data(record, row):
    path, _, n, *_ = record
    steps = [s for s in read(path)["steps"][:n-1] if s["action_type"]=="tool"]
    out, keys = [], []
    for step, t in zip(steps, row["timeline"], strict=True):
        raw = step.get("observation") or ""
        keys.append((step["action_name"],dump(step["action_input"]),digest(raw)))
        out.append(dict(tool=t["tool"], resource=t["resource"], status=t["status"],
                        failed_create=t["status"]=="observed" and "FailedCreate" in raw,
                        quota_text=t["status"]=="observed" and bool(re.search(r"exceeded quota|quota exceeded",raw,re.I))))
    return out, keys


def split_point(a,b):
    for i,(x,y) in enumerate(zip(a,b),1):
        if x!=y:
            return dict(step=i, change="tool" if x[0]!=y[0] else "arguments" if x[1]!=y[1] else "return")
    return dict(step=min(len(a),len(b))+1, change="length" if len(a)!=len(b) else "identical")


def main():
    with TemporaryDirectory() as d, redirect_stdout(StringIO()):
        flow, records = stage(Path(d))
        with engine(REPO) as rt:
            rules = rt.component.load_rules()
            rows = [replay(rec, rt, rules) for rec in records]
        need(digest(dump(rows))=="768e99b8e88102eded999f64dc7d9133e52dcac7b62c17b9bc6b8b7ee9b51477",
             "First pass not reproduced")
        sys.path.insert(0,str(REPO/"agents/cloudops_skill_agent"))
        from evaluation import load_ground_truth, prediction_scores
        result = []
        counts = Counter()
        for rec,row in zip(records,rows,strict=True):
            case = row["case"]
            gt = load_ground_truth(REPO/"process-label/boutique"/case[0],case[1])
            def grade(p):
                return prediction_scores([p],gt)
            group, flags, trace = describe(row,grade)
            if group not in ("object_only_wrong","both_wrong"):
                continue
            need(row["binding"]=="exact_receipt", "Unconfirmed origin")
            lead = row["draft"][0]
            wrong, right = [locations(rec,row,p["fault_object"]) for p in (lead,gt)]
            chain, keys = path_data(rec,row)
            other = []
            for alt,r in zip(records,rows,strict=True):
                if r is row or r["case"]!=case:
                    continue
                p = r["draft"][0]
                route, altkeys = path_data(alt,r)
                points = describe(r,grade)[2]["steps"]
                other.append(dict(route=route, divergence=split_point(keys,altkeys),
                                  first_truth=next((t["n"] for t in points if t["joint"]),None),
                                  first_object=bool(grade(p)["CA"]),first_joint=bool(grade(p)["JRA"]),
                                  final_joint=bool(r["final"] and grade(r["final"])["JRA"]),
                                  trace=locations(alt,r,gt["fault_object"]),
                                  tools=[s["tool"] for s in r["timeline"]]))
            counts.update(dict(n=1, mentioned=int(bool(right["mentions"])),direct=int(bool(right["direct"])),
                               sibling=int(bool(other)), sibling_correct=int(any(x["first_joint"] for x in other))))
            result.append(dict(route=chain, quota=gt["root_cause"] in validators.QUOTA_CAUSES, expected=right, lead=wrong, expected_family=family(gt["root_cause"]),
                               lead_family=family(lead["root_cause"]), siblings=other))
    print("AUDIT71 follow",dump(counts))
    for i,item in enumerate(result,1):
        print("AUDIT71 match"+str(i),dump(item))


if __name__=="__main__":
    main()
