"""Phase 59 scoring only. Bind the protected reply stream to the actual v2 settlements."""
from collections import Counter, defaultdict
from pathlib import Path
from statistics import mean, median
import json
import os
import sys
import tarfile

from blind_event_attribution import event_roles, coverage, change
from blind_event_register import COUNT, FROZEN, LIMIT, MODEL, inputs
from blind_node_review import INSTRUCTION, digest, dump
from blind_review_scoring import bind
from branch_ledger import SELECT, RESERVE, digest as fingerprint, fold, need, paths
from overnight_budget import billed_tokens


def estimate(pairs):
    """Keep the observed side fixed for incomplete pairs. Weight each case equally."""
    complete, lower, upper = (defaultdict(list) for _ in range(3))
    for case, a, b in pairs:
        if a is not None and b is not None:
            complete[case].append(b-a)
        lower[case].append((b if b is not None else 0) - (a if a is not None else 1))
        upper[case].append((b if b is not None else 1) - (a if a is not None else 0))
    values = [mean(items) for items in complete.values()]
    leave = [mean(values[:i]+values[i+1:]) for i in range(len(values))] if len(values)>1 else []
    return dict(planned=len(pairs), cases=len(lower), matched=sum(map(len,complete.values())),
                matched_cases=len(values), case_delta=mean(values) if values else None,
                better=sum(v>0 for v in values), worse=sum(v<0 for v in values),
                tied=sum(v==0 for v in values),
                worst=mean(map(mean,lower.values())) if lower else None,
                best=mean(map(mean,upper.values())) if upper else None,
                leave_min=min(leave, default=None), leave_max=max(leave, default=None))



def sensitivity(items):
    """Post-hoc complete-pair diagnostics. Never rescore missing responses."""
    by_case = defaultdict(list)
    by_order = defaultdict(list)
    for case, reduced, full, first, smaller, larger in items:
        by_case[case].append((reduced,full,larger-smaller))
        by_order[case].append((reduced,full) if first else (full,reduced))
    if not items:
        return {}
    differences = [v[5]-v[4] for v in items]
    case_cost = [sum(d for _,_,d in rows) for rows in by_case.values()]
    case_means = [mean(d for _,_,d in rows) for rows in by_case.values()]
    leave = [sum(case_cost)-d for d in case_cost] if len(case_cost) > 1 else []
    effects = [[f-r for r,f,_ in rows] for rows in by_case.values()]
    orders = [[a-b for a,b in rows] for rows in by_order.values()]
    return dict(reduced_case_accuracy=mean(mean(x[0] for x in rows) for rows in by_case.values()),
                full_case_accuracy=mean(mean(x[1] for x in rows) for rows in by_case.values()),
                repeated_cases=sum(len(x)>1 for x in effects),
                within_case_reversal=sum(min(x)<0<max(x) for x in effects),
                first_right=sum(a for rows in by_order.values() for a,b in rows),
                second_right=sum(b for rows in by_order.values() for a,b in rows),
                first_minus_second_case=mean(map(mean,orders)),
                provider_delta=sum(differences), provider_median_delta=median(differences),
                provider_case_mean_delta=mean(case_means),
                fewer_tokens=sum(d<0 for d in differences), more_tokens=sum(d>0 for d in differences),
                leave_case_total_min=min(leave,default=None),leave_case_total_max=max(leave,default=None),
                largest_saving=max(0,-min(differences)), largest_increase=max(0,max(differences)))


def score(panel, bank, replies, judge):
    need([r["prompt_sha256"] for r in replies] == [k for k,_ in bank[:len(replies)]],
         "Reply order or completeness mismatch")
    bound, usage = bind(panel, replies)
    texts = {r["prompt_sha256"]: r["text"] for r in replies}
    costs = defaultdict(Counter)
    by_key = {r["prompt_sha256"]: r["usage"] for r in replies}
    position = {key:i for i,(key,_) in enumerate(bank)}
    arms = defaultdict(Counter)
    transitions, shifts, joined = Counter(), Counter(), Counter()
    cases = defaultdict(set)
    references, order = defaultdict(Counter), defaultdict(Counter)
    pairs, details = [], []
    for row in panel:
        case = tuple(row["case"])
        reduced, full = row["prompts"]
        event = json.loads(full[len(INSTRUCTION):])["observations"][-1]
        roles = event_roles(event,row["status"])
        need((roles is None) == (reduced == full), "Invalid control")
        names = ["control"] if roles is None else ["reduced","full"]
        outcomes = []
        for arm, prompt in zip(names, row["prompts"][:len(names)], strict=True):
            key = digest(prompt)
            status, choice, _ = bound.get(key, ("missing",None,False))
            if status == "selected":
                status = "right" if judge(case, choice) else "wrong"
            value = int(status == "right") if status in ("right","wrong","abstain") else None
            arms[arm][status] += 1
            cases[arm+"_planned"].add(case)
            if key in bound:
                cases[arm+"_received"].add(case)
                u = by_key[key]
                costs[arm].update(prompt=u["prompt_tokens"], completion=u["completion_tokens"],
                                  provider=u["total_tokens"], ledger=billed_tokens(u))
            if value is not None:
                cases[arm+"_valid"].add(case)
            kind = status
            if choice is not None:
                refs = set(json.loads(texts[key])["evidence_ids"])
                kind = coverage(roles, refs, event)
                references[arm][kind+"_"+status] += 1
            outcomes.append((status, choice, value, kind))
        if roles is None:
            continue
        (sa, a, left, ca), (sb, b, right, cb) = outcomes
        pairs.append((case,left,right))
        if left is None or right is None:
            transitions["incomplete"] += 1
            continue
        label = sa+"_to_"+sb
        transitions[label] += 1
        shifts[change(a,b)+"_"+label] += 1
        joined[ca+"_to_"+cb+"_"+label] += 1
        first = "reduced_first" if position[digest(reduced)] < position[digest(full)] else "full_first"
        order[first][label] += 1
        details.append((case,left,right,first=="reduced_first",by_key[digest(reduced)]["total_tokens"],
                        by_key[digest(full)]["total_tokens"]))
    need(sum(row["ledger"] for row in costs.values()) == usage["charged"], "Duplicate arm cost")
    return dict(posthoc=sensitivity(details), arms=arms, costs=costs, cases={k:len(v) for k,v in cases.items()}, paired=estimate(pairs),
                transitions=transitions, choice_change=shifts, citations=references,
                paired_citations=joined, order=order, usage=usage)


def reconcile(doc, a, run, bank, payloads, raw, *, expected=COUNT):
    """The journal may end in a single open slot. Never invent an answer for it."""
    need(a["calls"] == expected and a["batch_cap"] == LIMIT and a["kind"] == "fixed"
         and a["model"] == MODEL and a["reserve"] == RESERVE
         and a["slots"] == list(map(fingerprint, payloads)), "Unregistered payloads")
    events = [e for e in doc["events"] if e["plan"] == a["plan"]]
    need(events and events[0]["kind"] == "claim" and events[0]["approval"] == a
         and all(e["run"] == run for e in events), "Wrong run")
    reserved = [e for e in events if e["kind"] == "reserve"]
    settled = [e for e in events if e["kind"] == "settle"]
    need(len(raw) <= len(settled) <= len(reserved) <= expected
         and len(reserved)-len(settled) <= 1, "Inconsistent serial journal")
    replies = []
    for i, entry in enumerate(reserved):
        key, prompt = bank[i]
        need(entry["index"] == i and entry["request"] == entry["slot"] == a["slots"][i]
             and digest(prompt) == key and payloads[i]["messages"] == [dict(role="user",content=prompt)],
             "Wrong prompt or slot")
        if i >= len(settled):
            continue
        row = settled[i]
        need(row["index"] == i and row["request"] == entry["request"], "Mismatched settlement")
        if i >= len(raw):
            continue
        response = raw[i]
        need(response["model"] == MODEL and response["id"] and
             fingerprint([MODEL,response["id"]]) == row["receipt"] and
             billed_tokens(response["usage"]) == row["debit"], "Unmatched response or usage")
        choices = response.get("choices") or []
        choice = choices[0] if len(choices) == 1 else {}
        replies.append(dict(prompt_sha256=key, model=MODEL, response_id=response["id"],
                            usage=response["usage"], status="received",
                            finish_reason=choice.get("finish_reason"),
                            text=(choice.get("message") or {}).get("content")))
    debit = sum(e["debit"] for e in settled)
    held = (len(reserved)-len(settled))*RESERVE
    need(debit+held <= LIMIT, "Budget exceeded")
    return replies, dict(reserved=len(reserved), settled=len(settled), saved=len(raw),
                         settled_tokens=debit, held_tokens=held, unreserved=expected-len(reserved))


def main():
    folder = Path(os.environ["RUNNER_TEMP"])
    run, pid = os.environ["EVENT_RUN"], os.environ["EVENT_PLAN"]
    panel, bank, payloads = inputs(folder/"saved.tar.gz")
    home = Path(paths(SELECT))
    def load(name):
        return json.loads((home/(name+".json")).read_bytes())
    act, cut, doc = load("activation"), load("opening"), load("journal")
    fold(doc,cut,SELECT,act["opening_sha256"])
    a = load("approvals/"+pid)
    need(load("plans/"+pid)["input_plan"] == FROZEN and
         act["authorized_plans"][pid]["approval_sha256"] == fingerprint(a), "Unapproved study")
    with tarfile.open(folder/"event59.tar.gz","r:gz") as archive:
        files = [m for m in archive.getmembers() if m.name == "v2-run/replies.jsonl"]
        need(len(files) == 1 and files[0].isfile() and files[0].size < 100_000_000, "Bad reply archive")
        raw = [json.loads(line) for line in archive.extractfile(files[0])]
    replies, accounting = reconcile(doc,a,run,bank,payloads,raw)
    print("RESULT59 accounting", dump(accounting))
    sys.path.insert(0, str(Path("agents/cloudops_skill_agent").resolve()))
    from evaluation import load_ground_truth, prediction_scores

    def judge(case, candidate):
        gt = load_ground_truth(Path("process-label/boutique").resolve()/case[0],case[1])
        need(gt.get("fault_object") and gt.get("root_cause"), "Missing scoring labels")
        return bool(prediction_scores([candidate],gt)["JRA"])

    result = score(panel,bank,replies,judge)
    if len(raw) == accounting["settled"]:
        need(result["usage"]["charged"] == accounting["settled_tokens"], "Lost usage")
    for key,value in result.items():
        print("RESULT59", key, dump(value))


if __name__ == "__main__":
    main()
