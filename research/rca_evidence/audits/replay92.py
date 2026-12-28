"""Offline-only placement comparisons on fixed phase 91 observations and extra owner probes."""
from contextlib import redirect_stdout
from io import StringIO
import json
from pathlib import Path
from statistics import mean
from tempfile import TemporaryDirectory
from types import SimpleNamespace as NS
from unittest.mock import patch

import replay88 as base
import replay91 as previous
from controller87 import (stage, engine, REPO, need, digest, dump, read, BASE, FIRST,
                          capture, metadata_canary, tool_steps, signature)
from discriminate90 import evaluate_gap, scope
from placement_notice91 import compact
from placement_sets92 import packet, owner_plan, KEYS, labels
from observation_helpers import label_map, field
from placement_observations import displayed_values
from controls92 import controls

LOCK = "cf93158175d36c33443f455e88ac9a703a5c1c7ffe872af753751c5280139089"
MODES = ("local", "multiple", "all")


def inspect(ledger):
    comparison = packet(ledger)
    if comparison:
        observed = {e["step"] for e in ledger.entries if e["status"]=="observed" and not e["error"]}
        need(set(comparison["refs"]) <= observed, "Unobserved comparison")
    return comparison


def extra_plan(ledger, registry, mode):
    return owner_plan(ledger,registry,mode) or ("leave_open",None)


def presence(ledger, reg, local):
    """Independent audit only. A missing key cannot be filled from a similar node name."""
    from runtime.core import ToolExecutor
    checks=[]
    if not local:
        return checks
    selector=labels(ledger.raw(local["pod_step"]))
    for n in ledger.facts("cluster")[0][1]["nodes"]:
        missing=set(selector)-set(n["labels"])
        if (not missing or not n["taints"]
                or any(k in n["labels"] and n["labels"][k]!=v for k,v in selector.items())):
            continue
        reply=ToolExecutor(reg).execute("DescribeResource",dict(resource_type="nodes",name=n["name"]))
        text=reply.get("observation") or ""
        seen=label_map(",".join(displayed_values(text,"Labels") or []))
        ok=bool(not reply["error"] and field(text,"Name")==n["name"] and seen)
        checks.append(dict(readable=ok,missing=len(missing),
                           found=len(missing.intersection(seen)) if ok else None,
                           value_looks_like_name=any(selector[k]==n["name"] for k in missing)))
    return checks


def run(rec, rt, rules):
    from tools.cloudops import create_k8s_tools, build_tool_registry
    first, report = previous.select(rec,rt,rules)
    original = tool_steps(rec)
    ns = read(rec[0])["metadata"]["namespace"]
    seq = original + first["extra"]
    loc = REPO/"benchmark/boutique"/rec[1][0]/rec[1][1]
    ledger = base.PlacementLedger(ns,rt.component,rules)
    earliest = first_packet = None
    for k,s in enumerate(seq,1):
        ledger.append(NS(**s))
        if earliest is None:
            first_packet = inspect(ledger)
            if first_packet:
                earliest = k
    local = inspect(ledger)
    if local:
        need(all(first_packet[k]==local[k] for k in ("minimal","blocked","alone")), "Changed comparison")
    legacy = None
    if report:
        s = scope(ledger)
        legacy = compact(report,len(s["nodes"]),s["p"][0])
        need(legacy is not None, "Unexpected legacy abstention")
    out = dict(earliest=earliest, original=len(original), extra=first["extra"], legacy=legacy,
               local=local, before=base.view(ledger), probes={})
    with metadata_canary(loc) as guard:
        reg = build_tool_registry(create_k8s_tools(str(loc),system="boutique",fault_category=rec[1][0]))
        for mode in MODES[1:]:
            if not extra_plan(ledger,reg,mode)[1]:
                continue
            other = base.PlacementLedger(ns,rt.component,rules)
            for s in seq:
                other.append(NS(**s))
            with patch.object(base,"plan",extra_plan), patch.object(base,"DEPTH",2):
                trial = base.simulate(other,reg,mode)
            need(len(trial["extra"])==1 and trial["stop"]!="window", "Unexpected query")
            need([signature(vars(s)) for s in other.steps[:len(seq)]]==[signature(s) for s in seq],
                 "Prefix replaced")
            bound = inspect(other)
            if bound:
                need(bound["scope"]=="owner_bound" and
                     all(bound[k]==local[k] for k in ("minimal","alone","blocked")), "Invalid promotion")
            out["probes"][mode] = dict(extra=trial["extra"],status=trial["events"][0]["status"],
                                        bound=bound,pool=base.view(other))
        out["independent"]=presence(ledger,reg,local)
        need(not guard["label_read_attempts"],"Unexpected access")
    if "multiple" in out["probes"]:
        need(out["probes"]["multiple"]==out["probes"]["all"], "Different probe across arms")
    return out


def score(records, past, frozen):
    from evaluation import load_ground_truth, load_process_annotation, prediction_scores
    raw = (previous.replay89.HERE/"experiments/results/PLACEMENT_NOTICE.json").read_text()
    need(digest(raw)==LOCK,"Historical panel changed")
    ref = json.loads(raw)
    data = (previous.replay89.HERE/"experiments/results/PLACEMENT_GAPS.json").read_text()
    need(digest(data)==previous.LOCK,"Historical score reference changed")
    control = json.loads(data)
    rows = []
    for rec,(b,_,_),x,old,prev in zip(records,past,frozen,ref["rows"],control["rows"],strict=True):
        case = b["case"]
        root = REPO/"process-label/boutique"/case[0]
        label = load_ground_truth(root,case[1])
        ann = load_process_annotation(root,case[1])
        def grade(h):
            return prediction_scores([h],label)
        correct = bool(grade(b["draft"][0])["JRA"])
        need(correct==old["correct"] and bool(x["legacy"])==old["delivered"]
             and len(x["extra"])==old["extra"] and x["original"]==old["original"],"Cohort drift")
        if x["legacy"]:
            need(x["legacy"]["test"]==old["compact"]["test"],"Old test changed")
        seq = tool_steps(rec)+x["extra"]
        reference = previous.unpack(prev,"targeted")
        current = base.metrics(ann,seq)
        need(dump(current)==dump(reference["score"]), "Scoring drift")
        item = dict(id=old["id"],case=old["case"],correct=correct,legacy=old.get("kind"),
                    original=x["original"],prior_extra=len(x["extra"]),first=x["earliest"],
                    local=x["local"],independent=x["independent"],probes={})
        # Negative control, scored only after freezing. Never used to choose an action.
        if x["local"]:
            gains = x["local"]["alone"]
            top = [k for k,v in gains.items() if v>0 and v==max(gains.values())]
            by_key = {v:k for k,v in KEYS.items()}
            def hypothetical(k):
                return grade(dict(b["draft"][0],root_cause=by_key[k]))["JRA"]
            item["count_control"] = dict(
                unique=len(top)==1, selected=top[0] if len(top)==1 else None,
                hit=bool(hypothetical(top[0])) if len(top)==1 else None,
                supported_by_single=any(hypothetical(k) for k,v in gains.items() if v>0))
        for mode in MODES:
            q = x["probes"].get(mode)
            if mode!="local" and not q:
                continue
            observed = q["bound"] if q else x["local"]
            score = base.metrics(ann,seq+q["extra"]) if q else current
            need(set(score["hits"])>=set(current["hits"]), "Prior milestone lost")
            state = base.facts(q["pool"] if q else x["before"],grade)
            if not q:
                need(state==reference["after"], "Earlier evidence changed")
            item["probes"][mode] = dict(status=q["status"] if q else None,
                owner=bool(observed and observed["scope"]=="owner_bound"), bm=state["bm"],
                bml=state["bml"], strict=state["strict"],rival=state["rival"],
                mc=score["mc"],ee=score["ee"],ecr=score["ecr"])
        rows.append(item)
    return rows


def summarize(rows,mode):
    def metrics(x):
        return x["probes"].get(mode,x["probes"]["local"])
    changed = [x for x in rows if mode!="local" and mode in x["probes"]]
    res = dict(n=len(rows), cases=len({x["case"] for x in rows}),
               old=sum(bool(x["legacy"]) for x in rows), comparisons=sum(bool(x["local"]) for x in rows),
               preexisting=sum(bool(x["local"] and x["first"]<=x["original"]) for x in rows),
               added=len(changed), additional=len(changed)+sum(x["prior_extra"] for x in rows),
               changed_cases=len({x["case"] for x in changed}),
               ee_down=sum(metrics(x)["ee"]<x["probes"]["local"]["ee"] for x in changed),
               unobserved=sum(metrics(x)["status"]!="observed" for x in changed))
    for key in ("owner","bm","bml","strict","rival","ecr"):
        res[key] = sum(metrics(x)[key] for x in rows)
        res["new_"+key] = sum(metrics(x)[key] and not x["probes"]["local"][key] for x in changed)
    for key in ("mc","ee"):
        res[key]=round(mean(metrics(x)[key] for x in rows),6)
    return res


def main():
    if not __debug__:
        raise RuntimeError("Assertions required")
    with TemporaryDirectory() as d,redirect_stdout(StringIO()):
        _,records=stage(Path(d))
        with engine(REPO) as rt:
            rules=rt.component.load_rules()
            synthetic=controls(rt,rules)
            past=[capture(rec,rt,rules) for rec in records]
            need(digest(dump([r[0] for r in past]))==BASE and digest(dump([r[1] for r in past]))==FIRST,
                 "Historical binding changed")
            frozen=[run(rec,rt,rules) for rec in records]
            lock=digest(dump(frozen))
            rows=score(records,past,frozen)
        groups={"all":rows, "correct":[r for r in rows if r["correct"]],
                "wrong":[r for r in rows if not r["correct"]],
                "new_panel":[r for r in rows if r["local"] and not r["legacy"]]}
        summary={key:{m:summarize(items,m) for m in MODES} for key,items in groups.items()}
        counts=[r for r in rows if "count_control" in r and r["count_control"]["unique"]]
        changes=dict(n=len(counts),old=sum(r["correct"] for r in counts),
                     highest=sum(r["count_control"]["hit"] for r in counts),
                     right_to_wrong=sum(r["correct"] and not r["count_control"]["hit"] for r in counts),
                     wrong_to_right=sum(not r["correct"] and r["count_control"]["hit"] for r in counts),
                     single_support=sum(r["count_control"]["supported_by_single"] for r in counts))
        return dict(count_control=changes,phase91=LOCK,freeze=lock,model_calls=0,summary=summary,controls=synthetic,rows=rows)


if __name__=="__main__":
    print(json.dumps(main(),sort_keys=True,indent=2))
