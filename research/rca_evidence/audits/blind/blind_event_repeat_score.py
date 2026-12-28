"""Phase 60. Two independently accounted rounds. No provider client or request sending."""
from collections import Counter, defaultdict
from pathlib import Path
from statistics import mean
import json
import os
import sys
import tarfile

from blind_event_register import FROZEN, inputs
from blind_event_repeat import PREVIOUS, repeated
from blind_event_score import score, reconcile
from blind_node_review import digest, dump
from blind_review_scoring import bind
from branch_ledger import SELECT, digest as fingerprint, fold, need, paths


def outcome(bound, key, case, judge):
    status, candidate, _ = bound.get(key, ("missing",None,False))
    if status == "abstain":
        return (None, 0)
    if status != "selected":
        return (None, None)
    identity = (candidate["fault_object"],candidate["root_cause"])
    return identity, int(bool(judge(case,candidate)))


def case_mean(values):
    return mean(mean(v) for v in values.values()) if values else None


def direction(value):
    return "gain" if value > 0 else "loss" if value < 0 else "tie"


def crossover(panel, banks, answers, judge):
    positions = [{key:i for i,(key,_) in enumerate(bank)} for bank in banks]
    stats = defaultdict(Counter)
    effects = defaultdict(lambda:defaultdict(list))
    repeated = Counter()
    for row in panel:
        case = tuple(row["case"])
        keys = [digest(p) for p in row["prompts"]]
        a,b = keys
        need(a != b and [r[a]-r[b] for r in positions] in ([-1,1],[1,-1]),
             "Not an adjacent reversed pair")
        cells = [[outcome(bound, key, case, judge) for key in keys] for bound in answers]
        # Across all scheduled prefixes. Unknown cells retain both possible scores.
        for name, best in (("lower",False),("upper",True)):
            diffs = []
            for reduced,full in cells:
                l = reduced[1] if reduced[1] is not None else int(not best)
                r = full[1] if full[1] is not None else int(best)
                diffs.append(r-l)
            effects[name][case].append(mean(diffs))
        if any(v is None for t in cells for _,v in t):
            repeated["incomplete"] += 1
            continue
        repeated["complete"] += 1
        deltas, ordering = [], []
        for i,(reduced,full) in enumerate(cells):
            delta = full[1]-reduced[1]
            deltas.append(delta)
            ordering.append(delta if positions[i][b] < positions[i][a] else -delta)
            stats["cross_view"]["changed" if reduced[0]!=full[0] else "same"] += 1
            stats["cross_view"]["accuracy_flips"] += int(delta!=0)
        repeated[direction(deltas[0])+"_to_"+direction(deltas[1])] += 1
        for i,label in enumerate(("reduced","full")):
            left,right = cells[0][i],cells[1][i]
            choice = "changed" if left[0]!=right[0] else "same"
            for arm in (label,"same_input"):
                stats[arm][choice] += 1
                stats[arm]["accuracy_flips"] += int(left[1]!=right[1])
                stats[arm][direction(right[1]-left[1])] += 1
            effects[label][case].append((left[1]+right[1])/2)
        effects["complete"][case].append(mean(deltas))
        effects["first_minus_second"][case].append(mean(ordering))
        within = sum(x[0]!=y[0] for x,y in zip(*cells))
        between = sum(l[0]!=r[0] for l,r in cells)
        effects["cross_minus_repeat_switch"][case].append((between-within)/2)
    values = list(map(mean,effects["complete"].values()))
    leave = [mean(values[:i]+values[i+1:]) for i in range(len(values))] if len(values)>1 else []
    return dict(reproducibility=repeated, comparisons=stats,
                case_weighted={k:case_mean(v) for k,v in effects.items()},
                cases=dict(planned=len(effects["lower"]), complete=len(values),
                           better=sum(x>0 for x in values), worse=sum(x<0 for x in values),
                           tied=sum(x==0 for x in values), leave_min=min(leave,default=None),
                           leave_max=max(leave,default=None)))


def readback(tmp, tag, batch, pid, run, ledger):
    panel, bank, payloads = batch
    home = Path(paths(SELECT))
    a = json.loads((home/"approvals"/(pid+".json")).read_bytes())
    act = json.loads((home/"activation.json").read_bytes())
    plan = json.loads((home/"plans"/(pid+".json")).read_bytes())
    need(plan["input_plan"] == FROZEN and fingerprint(plan) == a["plan_document_sha256"]
         and a["plan"] == pid and act["authorized_plans"][pid]["approval_sha256"] == fingerprint(a),
         "Unapproved input or plan")
    with tarfile.open(tmp/("event"+tag+".tar.gz"),"r:gz") as archive:
        files = [m for m in archive.getmembers() if m.name == "v2-run/replies.jsonl"]
        need(len(files)==1 and files[0].isfile() and files[0].size < 100_000_000, "Bad reply stream")
        raw = [json.loads(line) for line in archive.extractfile(files[0])]
    replies, accounting = reconcile(ledger, a, run, bank, payloads, raw, expected=len(bank))
    print("RESULT60 accounting"+tag,dump(accounting))
    answers,usage = bind(panel,replies)
    need(len(replies) == accounting["settled"] and usage["charged"] == accounting["settled_tokens"],
         "Settlement or cost mismatch")
    return answers,replies


def main(*, mechanisms=False):
    tmp = Path(os.environ["RUNNER_TEMP"])
    home = Path(paths(SELECT))
    ledger,cut,act = [json.loads((home/(n+".json")).read_bytes())
                      for n in ("journal","opening","activation")]
    fold(ledger,cut,SELECT,act["opening_sha256"])
    before,after = inputs(tmp/"saved.tar.gz"), repeated(tmp/"saved.tar.gz")
    old,prior = readback(tmp,"59",before,PREVIOUS,"51645376056",ledger)
    new,current = readback(tmp,"60",after,os.environ["EVENT_PLAN"],os.environ["EVENT_RUN"],ledger)
    need(not {r["response_id"] for r in prior}.intersection(r["response_id"] for r in current),
         "Reused response ID")
    sys.path.insert(0,str(Path("agents/cloudops_skill_agent").resolve()))
    from evaluation import load_ground_truth, prediction_scores

    def judge(case,candidate):
        gt = load_ground_truth(Path("process-label/boutique").resolve()/case[0],case[1])
        need(gt.get("fault_object") and gt.get("root_cause"),"Missing ground truth")
        return bool(prediction_scores([candidate],gt)["JRA"])

    previous = score(before[0],before[1],prior,judge)
    published = json.loads((Path(__file__).resolve().parents[2]/"experiments/results/BLIND_EVENT_RESULTS.json").read_bytes())
    need(all(value==published["results"][k] for k,value in previous.items()), "Stage 59 drift")
    result = score(after[0],after[1],current,judge)
    for k,v in result.items():
        print("RESULT60", k, dump(v))
    comparisons = crossover(after[0],[before[1],after[1]],[old,new],judge)
    print("RESULT60 crossover",dump(comparisons))
    if mechanisms:
        from blind_event_mechanisms import audit
        baseline = json.loads((Path(__file__).resolve().parents[2]/"experiments/results/BLIND_EVENT_REPEAT_RESULTS.json").read_bytes())
        need(all(v==baseline["results"][k] for k,v in result.items())
             and comparisons==baseline["results"]["crossover"], "Stage 60 drift")
        audit(tmp,after[0],[old,new],[prior,current],judge)


if __name__ == "__main__":
    main()
