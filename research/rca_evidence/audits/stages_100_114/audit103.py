"""Replay v3 unmodified. Freeze online projections and local tool branches before scoring."""
from contextlib import nullcontext, redirect_stdout
from io import StringIO
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from replay98 import plan, tag
from replay99 import v3, registry, canonical, trajectory
from symptom102 import REPO, BASE, fixture, stage, engine, play, need, sha, encode
from reuse103 import project


def observe(rec, folder, rt, rules, ref):
    original = v3.advance
    projected = {}

    def monitor(acc, history, **opts):
        message = original(acc, history, **opts)
        if history:
            advice = acc.records[-1]
            result = project(acc.ledger, advice)
            if result is not None:
                projected[advice["request"]] = result
        return message

    with patch.object(v3, "advance", monitor):
        _, info, steps = play(rec, folder)
    need([sha(s["prompt"]) for s in steps] == [r["a"] for r in ref["rows"]], "Input changed")
    tools = trajectory(steps)
    exact = rec[-1] == "exact_receipt" and not info["drift"] and not any(s.get("error") for s in tools)
    need(exact == ref["exact"] and info["short"] == ref["short"], "Cohort changed")
    for j, result in projected.items():
        fixture.check_source(steps, steps[j-1], result["refs"])
    if not exact:
        return None
    advice = fixture.read(folder/"advice.json")[-1] if len(steps)>1 else {}
    packet = advice.get("packet") or {}
    if not packet.get("check") or steps[-1]["action_type"] != "submit":
        need(not projected, "New service offer outside the published terminal panel")
        return None
    need(not projected or set(projected) == {len(steps)}, "Multiple service checks")
    case = rec[1]
    ns = fixture.read(rec[0])["metadata"]["namespace"]
    reg = registry(case)
    wire = packet["check"]
    first = canonical(wire["tool"], wire["arguments"], reg, ns)
    with fixture.metadata_canary(REPO/"benchmark/boutique"/case[0]/case[1]) as guard:
        initial, trail, states = plan(tools, ns, reg, rt, rules)
    need(not guard["label_read_attempts"], "Label access")
    need(initial == "offer" and trail and first == trail[0][0] and packet["goals"] == trail[0][1],
         "Renewed action differs from the submitted prefix")
    need(len(states) == len(trail)+1 and not any(s["error"] for _,_,s in trail), "Incomplete branch")
    return dict(trace=ref["trace"], group=ref["group"], request=len(steps),
                carry=advice["reason"]=="carry", projection=projected.get(len(steps)),
                case=case, tools=tools, states=states, trail=trail)


def grade(session, prior, event):
    from evaluation import (load_ground_truth, prediction_scores, load_process_annotation,
                            agent_trajectory, evaluate_trajectory)
    row = dict(session)
    family, case = row.pop("case")
    tools, states, trail = row.pop("tools"), row.pop("states"), row.pop("trail")
    p = REPO/"process-label/boutique"/family
    ann = load_process_annotation(p, case)
    label = load_ground_truth(p, case)

    def supported(state):
        for identity in state:
            cause, sep, obj = identity.partition("@")
            if sep and prediction_scores([dict(root_cause=cause, fault_object=obj)], label)["JRA"]:
                return True
        return False

    def score(seq):
        return evaluate_trajectory(ann, agent_trajectory(dict(steps=seq)))

    def auto(result):
        return set(result.established_ids)-set(result.manual_review_milestones)

    baseline = score(tools)
    path = []
    seq = list(tools)
    for (key, goals, step), state in zip(trail, states[1:], strict=True):
        seq.append(step)
        after = score(seq)
        path.append(dict(action=tag(key), goals=goals, joint=supported(state),
                         added=len(auto(after)-auto(baseline)),
                         closes=not baseline.process_complete and after.process_complete
                                and not after.manual_review_milestones))
    row.update(correct=prior["correct"], joint_before=supported(states[0]), path=path)
    need(row["group"] == prior["case_group"] and row["joint_before"] == prior["baseline_bm"]
         and (path[-1]["joint"] and not row["joint_before"]) == prior["add_bm"], "Support drift")
    need(row["request"] == event["request"]+event["selects"] and row["carry"] == event["carry"]
         and (path[0]["action"],path[0]["added"],path[0]["closes"]) ==
             (event["proposed"],event["late_added"],event["closes"]), "First step changed")
    for new, old in zip(path, prior["route"], strict=True):
        need((new["action"],new["added"],new["closes"]) ==
             (old["action"],old["gain"],old["finish"]), "Chain changed")
    return row


def audit():
    refs = fixture.read(BASE/"experiments/results/STATE_GUIDANCE.json")["traces"]
    sessions = []
    with TemporaryDirectory() as d, redirect_stdout(StringIO()):
        root = Path(d)
        _, records = stage(root)
        with engine(REPO) as rt, patch("native_treatment.engine", lambda root:nullcontext(rt)):
            rules = rt.component.load_rules()
            for rec, ref in zip(records, refs, strict=True):
                row = observe(rec, root/str(ref["trace"]), rt, rules, ref)
                if row:
                    sessions.append(row)
    # Exclude model text and environment-specific timings from the fingerprint.
    frozen = sha(encode([dict(r, tools=[[s[k] for k in ("step_id","action_name","action_input","observation")]
                                       for s in r["tools"]]) for r in sessions]))
    prior = fixture.read(BASE/"experiments/results/MISSED_EVIDENCE.json")["rows"]
    history = fixture.read(BASE/"experiments/results/SYMPTOM_HISTORY102.json")["rows"]
    submits = [(r["trace"],e) for r in history for e in r["events"] if e["outcome"]=="submit"]
    need(len(refs)==139 and sum(len(r["rows"]) for r in refs)==909 and len(sessions)==20
         and [i for i,_ in submits]==[r["trace"] for r in sessions], "Terminal sample drift")
    rows = [grade(r, prior[i-1], e) for r,(i,e) in zip(sessions,submits,strict=True)]
    return dict(frozen=frozen, requests=909, exact=len(history), rows=rows)


if __name__ == "__main__":
    with redirect_stdout(StringIO()):
        report = audit()
    print("RESULT103",encode(report))
