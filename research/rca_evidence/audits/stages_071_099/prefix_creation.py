"""Offline branching from observed inventories. No model, no changes to runtime."""
from collections import Counter, defaultdict
from contextlib import redirect_stdout
from io import StringIO
from pathlib import Path
import re
import sys
from tempfile import TemporaryDirectory
from types import SimpleNamespace

from object_trajectory import stage, replay, read, engine, REPO, digest, dump, need, bm, snapshot, gap
from cdea_actions import select_check, validated_arguments
from cdea_advisor import CDEAAdvisor, select_advice
from native_cdea_acquisition import NativeCDEA
from observation_helpers import resource_type, action_key, inventory, rows
from asrs_snapshot import QUOTA_CAUSES

BASE = "768e99b8e88102eded999f64dc7d9133e52dcac7b62c17b9bc6b8b7ee9b51477"
LIST = ("GetResources", "deployments")
DETAIL = ("DescribeResource", "deployments")
OWNER = ("DescribeResource", "replicasets")
ARMS = {"inventory": (LIST, DETAIL, OWNER), "visible": (DETAIL, OWNER)}


def anchor(step, status, ns):
    a = step.get("action_input") or {}
    if (status != "observed" or step.get("error") or step["action_name"] != "GetResources"
            or a.get("namespace") != ns or a.get("name") or a.get("label_selector")):
        return None
    raw = step["observation"]
    if resource_type(a) == "pods" and inventory(raw):
        return "inventory"
    if resource_type(a) == "deployments" and any(
            len(v)>1 and re.fullmatch(r"0/[1-9]\d*", v[1]) for v in rows(raw, ["NAME", "READY"]).values()):
        return "visible"
    return None


def code(tool, args):
    return tool + "/" + (resource_type(args) or "-")


def point(tool, args, raw, status, pool, registry, ns):
    valid = validated_arguments(tool, args, registry, ns)
    observed = status == "observed"
    return dict(action=code(tool,args), status=status, pool=pool,
                receipt=digest(dump([action_key(tool, valid), raw])) if observed and valid is not None else None,
                failed=observed and "FailedCreate" in raw,
                quota=observed and bool(re.search(r"exceeded quota|quota exceeded",raw,re.I)))


def choose(ledger, registry, expected):
    state = SimpleNamespace(metadata={"namespace":ledger.namespace}, history=ledger.steps)
    question, checks, refs = CDEAAdvisor(None, registry, None).discovery_choices(state)
    if not checks:
        return None, "no_offer"
    check = select_advice(question, checks, None)
    if not check:
        return None, "no_selection"
    if (check.tool, resource_type(check.arguments)) != expected:
        return None, "other_" + code(check.tool, check.arguments)
    offers = [dict(tool=check.tool, arguments=check.arguments, basis=ref,
                   supports="A controller has a readiness gap or creation failure.",
                   challenges="The controller has no visible readiness gap or creation failure.") for ref in refs]
    chosen, _ = select_check(offers, ledger, registry)
    if chosen is None:
        return None, "inadmissible"
    args = validated_arguments(chosen["tool"],chosen["arguments"],registry,ledger.namespace)
    need(args is not None and args.get("namespace")==ledger.namespace, "Scope changed")
    return dict(tool=chosen["tool"], arguments=args), "read"


def branch(prefix, ns, rt, rules, tools, registry, arm):
    ledger = gap.OnlineLedger(ns,rt.component,rules)
    for s in prefix:
        ledger.append(SimpleNamespace(**s))
    planner = NativeCDEA(ledger,tools,registry,rt.component,rules)
    out = dict(at=len(prefix), walk=[], stop="limit", menus=[])
    for expected in ARMS[arm]:
        planned, _ = planner._plan()
        checks = planned[1] if planned else []
        wire, reason = choose(ledger,registry,expected)
        menu = sorted({code(c.tool,c.arguments) for c in checks})
        same = bool(wire and any(c.tool==wire["tool"] and
                    validated_arguments(c.tool,c.arguments,registry,ns)==wire["arguments"] for c in checks))
        out["menus"].append(dict(menu=menu, offered=same))
        if not wire:
            out["stop"] = reason
            break
        raw, e = gap.read_once(ledger,registry,wire)
        ledger.steps[-1].action_type = "tool"
        out["walk"].append(point(e["tool"],e["args"],raw,e["status"],
                                 snapshot(gap.candidate_view(ledger,[])),registry,ns))
        if e["status"] != "observed":
            out["stop"] = "unobserved"
            break
    return out


def variants(rec, base, rt, rules):
    from tools.cloudops import create_k8s_tools, build_tool_registry
    path, case, n, *_ = rec
    trace = read(path)
    ns = trace["metadata"]["namespace"]
    steps = [s for s in trace["steps"][:n-1] if s["action_type"]=="tool"]
    tools = create_k8s_tools(str(REPO/"benchmark/boutique"/case[0]/case[1]),
                             system="boutique", fault_category=case[0])
    registry = build_tool_registry(tools)
    result = {"history":[]}
    for k,(s,t) in enumerate(zip(steps,base["timeline"],strict=True),1):
        arm = anchor(s,t["status"],ns)
        if arm and arm not in result:
            result[arm] = branch(steps[:k],ns,rt,rules,tools,registry,arm)
        result["history"].append(point(t["tool"],s.get("action_input") or {},s.get("observation") or "",
                                       t["status"],t["pool"],registry,ns))
    return result


def indicators(path, grade):
    pool = path[-1]["pool"] if path else []
    hits = [p for p in pool if grade(p)["JRA"]]
    return dict(failed=any(t["failed"] for t in path), quota=any(t["quota"] for t in path),
                obj=any(grade(p)["CA"] for p in pool), joint=bool(hits), bm=any(map(bm,hits)),
                strict=any(p["flags"]==["supported"]*4 for p in hits))


def compare(result,arm,grade):
    hist = result["history"]
    b = result.get(arm)
    c = Counter(n=1)
    if not b:
        return c, dict(stop="no_anchor")
    k, walk = b["at"], b["walk"]
    c["anchor"] = 1
    c["stop_"+b["stop"]] = 1
    c["empty_menu"] = int(not b["menus"][0]["menu"])
    m = len(walk)
    prefix, future = hist[:k], hist[k:]
    before = indicators(prefix,grade)
    after = indicators(prefix+walk,grade)
    orig = indicators(hist[:k+m],grade)
    equal = len(future)>=m
    receipts = {t["receipt"] for t in future if t["receipt"]}
    c.update(read=int(m>0), calls=m, observed=sum(t["status"]=="observed" for t in walk),
             future_match=sum(t["receipt"] in receipts for t in walk),
             same_first=int(bool(m and b["menus"][0]["offered"])),
             same_menu=sum(t["offered"] for t in b["menus"]),
             paired=int(m>0 and equal), shorter=int(m>0 and not equal))
    for field in before:
        if after[field] and not before[field]:
            c["new_"+field] += 1
        if before[field] and not after[field]:
            c["lost_"+field] += 1
        if m and equal:
            if after[field] and not orig[field]:
                c["gain_"+field] += 1
            if orig[field] and not after[field]:
                c["loss_"+field] += 1
    def flags(path):
        return [name for name,v in indicators(path,grade).items() if v]
    detail = dict(at=k, stop=b["stop"], menus=b["menus"], before=flags(prefix),
                  actual=[t["action"] for t in future[:len(ARMS[arm])]],
                  matched=flags(hist[:k+m]) if equal and m else None,
                  walk=[dict(action=t["action"],status=t["status"],flags=flags(prefix+walk[:i]))
                        for i,t in enumerate(walk,1)])
    return c,detail


def main():
    with TemporaryDirectory() as d, redirect_stdout(StringIO()):
        _,records = stage(Path(d))
        with engine(REPO) as rt:
            rules = rt.component.load_rules()
            base = [replay(r,rt,rules) for r in records]
            need(digest(dump(base))==BASE,"Phase 71 binding changed")
            paths = [variants(r,b,rt,rules) for r,b in zip(records,base,strict=True)]
    print("AUDIT72 freeze",dump(dict(base=BASE,paths=digest(dump(paths)),n=len(paths))),flush=True)
    sys.path.insert(0,str(REPO/"agents/cloudops_skill_agent"))
    from evaluation import load_ground_truth, prediction_scores
    counts, cases = defaultdict(Counter), defaultdict(set)
    wrong = 0
    for b,v in zip(base,paths,strict=True):
        case = b["case"]
        label = load_ground_truth(REPO/"process-label/boutique"/case[0],case[1])
        need(label.get("fault_object") and label.get("root_cause"),"Missing label")
        def grade(p):
            return prediction_scores([p],label)
        lead = grade(b["draft"][0])
        group = "correct" if lead["JRA"] else "mechanism" if lead["CA"] else "object"
        detail = dict(binding=b["binding"],quota_label=label["root_cause"] in QUOTA_CAUSES)
        for arm in ARMS:
            c,detail[arm] = compare(v,arm,grade)
            for tag in ("all",group,b["binding"],"quota" if detail["quota_label"] else "other"):
                key = arm+"_"+tag
                counts[key].update(c)
                for flag in ("n","read","new_joint","gain_joint","loss_joint","new_bm","gain_bm","loss_bm"):
                    if c[flag]:
                        cases[key,flag].add(case)
        if group=="object":
            wrong += 1
            print("AUDIT72 trace"+str(wrong),dump(detail))
    need(wrong==6,"Object cohort changed")
    for key,c in counts.items():
        c.update({"cases_"+f:len(s) for (tag,f),s in cases.items() if tag==key})
        print("AUDIT72",key,dump(c))


if __name__=="__main__":
    main()
