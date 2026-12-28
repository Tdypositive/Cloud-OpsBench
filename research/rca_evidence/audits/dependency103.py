"""Post-hoc receipt deletion. A retained future receipt is never an executable shortcut."""
from contextlib import redirect_stdout
from io import StringIO
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace

from replay98 import plan, bound, PlacementLedger, options, registry, tag
from symptom102 import REPO, BASE, fixture, stage, engine, need, sha, encode, trajectory


def replay(steps, ns, rt, rules):
    ledger = PlacementLedger(ns, rt.component, rules)
    for s in steps:
        ledger.append(SimpleNamespace(**dict({"prompt":""}, **s)))
    return bound(ledger)


def reconstruct(rec, index, rt, rules):
    file, case, n = rec[:3]
    saved = fixture.read(file)
    ns = saved["metadata"]["namespace"]
    tools = trajectory(saved["steps"][:n-1])
    reg = registry(case)
    with fixture.metadata_canary(REPO/"benchmark/boutique"/case[0]/case[1]) as guard:
        initial, trail, states = plan(tools, ns, reg, rt, rules)
        need(initial=="offer" and trail and len(states)==len(trail)+1, "Inconsistent branch")
        keys = [k for k, _, _ in trail]
        reads = [s for _, _, s in trail]
        start = set(options(tools, ns, reg))
        after = set(options(tools+reads[:1], ns, reg))
        need(replay(tools+reads, ns, rt, rules)==states[-1], "Rebuild mismatch")
        # Preserve identifiers, then close the numbering gap as a sensitivity check.
        rest = reads[1:]
        without = replay(tools+rest, ns, rt, rules)
        compact = [dict(s, step_id=s["step_id"]-1) for s in rest]
        need(replay(tools+compact, ns, rt, rules)==without, "Step-sensitive deletion")
    need(not guard["label_read_attempts"], "Label access")
    return dict(trace=index, case=case, actions=[tag(k) for k in keys], states=states,
                without=without, second_prior=keys[1] in start if rest else None,
                second_after=keys[1] in after if rest else None)


def score(raw, prior):
    from evaluation import load_ground_truth, prediction_scores
    row = dict(raw)
    family, name = row.pop("case")
    label = load_ground_truth(REPO/"process-label/boutique"/family, name)

    def positives(state):
        return [x for x in state if prediction_scores([dict(
            fault_object=x.partition("@")[2], root_cause=x.partition("@")[0])], label)["JRA"]]

    states = row.pop("states")
    held = row.pop("without")
    flags = [bool(positives(s)) for s in states]
    need(row["trace"]==prior["trace"] and row.pop("actions")==[p["action"] for p in prior["path"]]
         and flags==[prior["joint_before"]]+[s["joint"] for s in prior["path"]], "Different trajectory")
    row.update(group=prior["group"], joint_without_first=bool(positives(held)),
               candidates=[len(s) for s in states], without_count=len(held))
    return row


def audit():
    # Select the entire previously audited cohort before reading support or gains.
    historical = fixture.read(BASE/"experiments/results/SYMPTOM_HISTORY102.json")["rows"]
    indices = [r["trace"] for r in historical if any(e["outcome"]=="submit" for e in r["events"])]
    need(len(indices)==20, "Incomplete panel")
    with TemporaryDirectory() as d:
        _, records = stage(Path(d))
        with engine(REPO) as rt:
            rules = rt.component.load_rules()
            frozen = [reconstruct(records[i-1], i, rt, rules) for i in indices]
    digest = sha(encode(frozen))
    prior = fixture.read(BASE/"experiments/results/EVIDENCE_REUSE103.json")["rows"]
    return dict(frozen=digest,rows=[score(r,p) for r,p in zip(frozen,prior,strict=True)])


if __name__=="__main__":
    with redirect_stdout(StringIO()):
        report = audit()
    print("DELETION103", encode(report))
