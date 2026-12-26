"""Development-only first-draft replay. No model, acceptance, or native suffix replay."""
from contextlib import redirect_stdout
from io import StringIO
from pathlib import Path
import json
import sys
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest.mock import patch

from archive_review_pairs import identity
from asrs_bounded import bounded_certificate
from cdea_actions import select_check
from native_cdea_acquisition import NativeCDEA
from object_trajectory import snapshot
from prefix_creation import LIST, DETAIL, OWNER, anchor, choose, point
from prefix_horizon import (BASE, FIRST, LATER, REPO, capture, digest, dump, engine, flags,
                            gap, metrics, need, read, score, stage, tool_steps, window)
from prefix_roles import OBS

HORIZONS = (1, 2, 3)


def focused_offer(rows, ledger, registry):
    """Propose the sole check for a unique BML candidate. No ground truth or budget."""
    linked = [(c, info) for c, info in rows
              if all(c.conditions[k].value == "supported" for k in "BML")]
    if len(linked) != 1 or linked[0][0].conditions["X"].value != "unknown":
        return None
    offers = linked[0][1].get("graded_competition_next_checks") or []
    if len(offers) != 1:
        return None
    wire, _ = select_check(offers, ledger, registry)
    return wire


def base_offer(ledger, registry, rt, rules):
    """Observe a single native selection at dispatch, before any automatic continuation."""
    planner = NativeCDEA(ledger, None, registry, rt.component, rules)
    with patch.object(planner, "_dispatch", return_value=None) as dispatch:
        planner._acquire({}, None, recovery=False)
    if not dispatch.called:
        return None
    need(dispatch.call_count == 1, "Unexpected multiple dispatches")
    return dispatch.call_args.args[2]


def view(rows):
    return [dict(p, bounded=bool(bounded_certificate(c, info)))
            for p, (c, info) in zip(snapshot(rows), rows, strict=True)]


def observe(ledger, registry, wire):
    raw, e = gap.read_once(ledger, registry, wire)
    ledger.steps[-1].action_type = "tool"
    pool = view(gap.candidate_view(ledger, []))
    event = point(e["tool"], e["args"], raw, e["status"], pool, registry, ledger.namespace)
    event["step"] = dict(action_type="tool", action_name=e["tool"],
                         action_input=e["args"], observation=raw)
    return event


def controller(ledger, registry):
    """Follow only a forward path. End this probe if another task takes priority."""
    pending = (LIST, DETAIL, OWNER)
    path = []
    while pending:
        for kind in pending:
            wire, reason = choose(ledger, registry, kind)
            if wire or not reason.startswith("other_"):
                break
        if not wire:
            return path, reason
        event = observe(ledger, registry, wire)
        path.append(event)
        if not event["receipt"]:
            return path, "unobserved"
        pending = pending[pending.index(kind)+1:]
    return path, "owner_read"


def full_path(rec, rt, rules, mode):
    from tools.cloudops import create_k8s_tools, build_tool_registry
    case = rec[1]
    reg = build_tool_registry(create_k8s_tools(str(REPO/"benchmark/boutique"/case[0]/case[1]),
                                               system="boutique", fault_category=case[0]))
    ns = read(rec[0])["metadata"]["namespace"]
    ledger = gap.OnlineLedger(ns, rt.component, rules)
    eligible = None
    for step in tool_steps(rec):
        ledger.append(SimpleNamespace(**step))
        if eligible is None and anchor(step, ledger.entries[-1]["status"], ns) == "inventory":
            # Evaluate the historical trigger without reading an alternative observation.
            eligible = choose(ledger, reg, LIST)[0] is not None
    before = view(gap.candidate_view(ledger, []))
    walk, reason = controller(ledger, reg)
    tail = []
    if reason == "owner_read" and eligible:
        for _ in HORIZONS:
            rows = gap.candidate_view(ledger, [])
            preferred = focused_offer(rows, ledger, reg) if mode == "priority" else None
            wire = preferred or base_offer(ledger, reg, rt, rules)
            if not wire:
                break
            event = observe(ledger, reg, wire)
            event["preferred"] = preferred is not None
            tail.append(event)
            if not event["receipt"]:
                break
    return dict(eligible=bool(eligible), before=before, walk=walk, stop=reason, tail=tail)


def notice(before, after, draft, *, require_local=False):
    """Shadow evidence delivery only. Never change, block, or accept a draft."""
    linked = [p for p in after if p["flags"][:3] == ["supported"]*3]
    if len(linked) != 1 or not draft or any("conflict" in p["flags"] for p in after):
        return None
    candidate = linked[0]
    if candidate["flags"][3] not in ("supported", "unknown"):
        return None
    if require_local and not candidate["bounded"]:
        return None
    target = identity(candidate)
    if target == identity(draft[0]):
        return None
    if any(identity(p) == target and p["flags"][:3] == ["supported"]*3 for p in before):
        return None
    rank = next((i for i,p in enumerate(draft, 1) if identity(p) == target), None)
    return dict(candidate=candidate, rank=rank)


def notifications(row, draft):
    if not row["eligible"] or not row["walk"]:
        return {}
    paths = dict(controller=row["walk"], base=row["walk"]+row["base"],
                 priority=row["walk"]+row["priority"])
    out = {}
    for key, path in paths.items():
        for local in (False,True):
            result = notice(row["before"], path[-1]["pool"], draft, require_local=local)
            if result:
                out[key + ("_local" if local else "")] = result
    return out


def experiment(records, data, rt, rules):
    results = []
    for rec, (base, early, *_) in zip(records, data, strict=True):
        x = full_path(rec, rt, rules, "base")
        need(x["eligible"] == bool(early.get("inventory", {}).get("walk")), "Trigger drift")
        pool = base["timeline"][-1]["pool"] if base["timeline"] else []
        need([{k:v for k,v in p.items() if k != "bounded"} for p in x["before"]] == pool,
             "Unexpected first-draft state")
        tail = x.pop("tail")
        if x["eligible"] and x["stop"] == "owner_read":
            other = full_path(rec, rt, rules, "priority")
            alt = other.pop("tail")
            need(other == x, "Different intervention point")
        else:
            alt = []
        results.append(dict(x, base=tail, priority=alt))
    return results


def evaluate(pool, steps, ann, grade):
    proc = score(ann, steps)
    matched = [p for p in pool if grade(p)["JRA"]]
    return dict(mc=proc.milestone_coverage, eoc=proc.evidence_order_coverage,
                complete=proc.process_complete, bml=flags(pool, grade)["bml"],
                strict=any(p["flags"] == ["supported"]*4 for p in matched),
                bounded=any(p["bounded"] for p in matched),
                rival_bml=any(p["flags"][:3] == ["supported"]*3 and not grade(p)["JRA"]
                              for p in pool))


def stages(row):
    yield "original", []
    walk = row["walk"]
    yield "controller", walk
    first = row["priority"][:1]
    yield "only_unique", walk + [p for p in first if p["preferred"]]
    for h in HORIZONS:
        for arm in ("base", "priority"):
            yield arm + str(h), walk + row[arm][:h]


def compare_delay(rec, early, late, calls, ann, grade):
    table = metrics(rec, early, late, calls, ann, grade)
    d, n = table[4]["delay"], table[4]["native"]
    mid = table[d["reads"]]["native"] if d["reads"] else n
    need(mid["reads"] == d["reads"], "Unequal read counts")
    at, walk = window(early, late, "delay", 4)
    observed = early["history"][at:at+len(walk)]
    match = bool(walk) and all(a["receipt"] and a["receipt"] == b["receipt"]
                               for a, b in zip(walk, observed, strict=True))
    return dict(native=n["mc"], equal=mid["mc"], delay=d["mc"], reads=d["reads"],
                native_reads=n["reads"], same_path=match, order_loss=d["ordered"] < mid["ordered"])


def summarize(rows, key):
    values = [r["scores"][key] for r in rows]
    return dict(n=len(rows), cases=len({r["case"] for r in rows}),
                active=sum(v["reads"] > 0 for v in values),
                **{k:sum(v[k] for v in values) for k in values[0]})


def pairs(rows, h):
    a, b = "base"+str(h), "priority"+str(h)
    pairs = [(r["scores"][a], r["scores"][b]) for r in rows
             if len(r["base"]) >= h and len(r["priority"]) >= h]
    need(all(x["reads"] == y["reads"] for x,y in pairs), "Unpaired priorities")
    out = {"n":len(pairs)}
    for key in ("mc", "eoc", "complete", "bml", "bounded", "strict", "rival_bml"):
        out[key] = dict(up=sum(y[key] > x[key] for x,y in pairs),
                        down=sum(y[key] < x[key] for x,y in pairs))
    return out


def compact(result):
    """Share identical metric vectors within a trace. Preserve all windows."""
    states = []
    windows = {}
    for name, value in result.pop("scores").items():
        if value not in states:
            states.append(value)
        windows[name] = states.index(value)
    return dict(result, windows=windows, states=states)


def report(records, data, frozen, messages):
    sys.path.insert(0, str(REPO/"agents/cloudops_skill_agent"))
    from evaluation import load_ground_truth, prediction_scores, load_process_annotation
    case_ids, selected, outside = {}, [], []
    for rec, (base, early, late, calls, _), row, msg in zip(records, data, frozen, messages, strict=True):
        case = rec[1]
        root = REPO/"process-label/boutique"/case[0]
        label = load_ground_truth(root, case[1])
        ann = load_process_annotation(root, case[1])
        def grade(p):
            return prediction_scores([p], label)
        lead = grade(base["draft"][0])
        group = "correct" if lead["JRA"] else "mechanism" if lead["CA"] else "object"
        steps = tool_steps(rec)
        result = dict(case=case_ids.setdefault(case, len(case_ids)+1), lead=group, stop=row["stop"])
        result["historical_final"] = ("no_accepted_answer" if not base["final"] else
                                      "correct" if grade(base["final"])["JRA"] else "wrong")
        result["draft_size"] = len(base["draft"])
        result["historical_later_reads"] = base["later_tools"]
        result["binding"] = base["binding"]
        for arm in ("walk", "base", "priority"):
            result[arm] = [p["action"] for p in row[arm]]
        result["preferred"] = [p["preferred"] for p in row["priority"]]
        scores, cache = {}, {}
        for key, path in stages(row):
            receipts = tuple(p["receipt"] for p in path)
            need(all(receipts), "Unobserved read in replay")
            if receipts not in cache:
                pool = path[-1]["pool"] if path else row["before"]
                value = evaluate(pool, steps+[p["step"] for p in path], ann, grade)
                cache[receipts] = dict(value, reads=len(path))
            scores[key] = cache[receipts]
        if not row["eligible"]:
            result["scores"] = {k:scores[k] for k in ("original","controller")}
            outside.append(result)
            continue
        result["notice"] = {k:dict(rank=v["rank"], correct=bool(grade(v["candidate"])["JRA"]))
                            for k,v in msg.items()}
        result["same_final_receipts"] = (sorted(p["receipt"] for p in row["base"]) ==
                                         sorted(p["receipt"] for p in row["priority"]))
        result["delay"] = compare_delay(rec, early, late, calls, ann, grade)
        # A conditional policy consumes only the observed base path, after a
        # notice at the controller boundary. No future outcomes enter the trigger.
        scores["conditional"] = scores["base3" if "controller" in msg else "controller"]
        result["scores"] = scores
        selected.append(result)
    need(len(selected) == 38 and len(outside) == 101, "Cohort drift")
    losses = [r["delay"] for r in selected if r["delay"]["delay"] < r["delay"]["native"]]
    delay = dict(loss=len(losses), shorter=sum(d["reads"] < d["native_reads"] for d in losses),
                 matched=sum(d["same_path"] for d in losses),
                 lower=sum(d["delay"] < d["equal"] for d in losses),
                 equal=sum(d["delay"] == d["equal"] for d in losses),
                 higher=sum(d["delay"] > d["equal"] for d in losses))
    return dict(delay=delay, selected={k:summarize(selected,k) for k in selected[0]["scores"]},
                outside={k:summarize(outside,k) for k in ("original","controller")},
                paired={str(h):pairs(selected,h) for h in HORIZONS}, traces=[compact(dict(r)) for r in selected])


def main():
    with TemporaryDirectory() as d, redirect_stdout(StringIO()):
        _, records = stage(Path(d))
        with engine(REPO) as rt:
            rules = rt.component.load_rules()
            data = [capture(r,rt,rules) for r in records]
            hashes = [digest(dump([r[i] for r in data])) for i in (0,1,2)]
            need(hashes == [BASE,FIRST,LATER], "History changed")
            need(digest(dump([r[3:] for r in data])) == OBS, "Phase 73 receipts changed")
            frozen = experiment(records, data, rt, rules)
        messages = [notifications(row, item[0]["draft"])
                    for row,item in zip(frozen, data, strict=True)]
        freeze = dict(history=hashes, observations=OBS, paths=digest(dump(frozen)),
                      notices=digest(dump(messages)))
        result = report(records, data, frozen, messages)
    print(json.dumps(dict(phase=74, model_calls=0, freeze=freeze, **result),
                     sort_keys=True, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
