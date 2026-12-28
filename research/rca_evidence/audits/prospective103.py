"""Freeze predictions at the native pre-request hook, then run isolated snapshot branches."""
from contextlib import nullcontext, redirect_stdout
from io import StringIO
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from replay99 import v3, branch, check_key, registry, canonical, trajectory
from symptom102 import REPO, BASE, fixture, stage, engine, play, need, sha, encode
from dependency103 import replay
from opportunities98 import options, tag
from forecast103 import forecast


def predict(rec, folder, ref):
    base = v3.advance
    forecasts = {}

    def monitor(acc, history, **opts):
        msg = base(acc, history, **opts)
        if history:
            advice = acc.records[-1]
            value = forecast(acc.ledger, advice)
            if value is not None:
                key = check_key(advice["packet"], acc.registry, acc.ledger.namespace)
                need(key and advice["request"] not in forecasts, "Invalid forecast")
                forecasts[advice["request"]] = (value,key)
        return msg

    with patch.object(v3,"advance",monitor):
        _, info, steps = play(rec,folder)
    need([sha(s["prompt"]) for s in steps]==[x["a"] for x in ref["rows"]], "Input drift")
    exact = rec[-1]=="exact_receipt" and not info["drift"] and not any(s.get("error") for s in trajectory(steps))
    need(exact==ref["exact"] and info["short"]==ref["short"], "Cohort drift")
    if not exact:
        return []
    ns = fixture.read(rec[0])["metadata"]["namespace"]
    results = []
    for request,(value,key) in forecasts.items():
        row = dict(trace=ref["trace"], group=ref["group"], request=request,
                   short=info["short"], first=tag(key), **value)
        results.append((row,rec[1],ns,steps[:request-1],key))
    return results


def probe(session, rt, rules):
    row, case, ns, prefix, key = session
    reg = registry(case)
    before = trajectory(prefix)
    with fixture.metadata_canary(REPO/"benchmark/boutique"/case[0]/case[1]) as guard:
        start = set(options(before,ns,reg))
        reads, states = branch(prefix,dict(action=key),ns,reg,rt,rules,early=True)
        need(reads and not reads[0]["error"], "First observation missing")
        later = set(options(before+reads[:1],ns,reg))
        second = None
        omitted = []
        if len(reads)>1:
            s = reads[1]
            second = canonical(s["action_name"],s["action_input"],reg,ns)
            need(second is not None, "Unexpected follow-up")
            if not s["error"]:
                omitted = replay(before+[s],ns,rt,rules)
                compact = dict(s,step_id=reads[0]["step_id"])
                need(omitted==replay(before+[compact],ns,rt,rules), "Step-sensitive deletion")
        valid = [s for s in reads if not s["error"]]
        need(len(states)==len(valid)+1 and replay(before+valid,ns,rt,rules)==states[-1], "Ledger mismatch")
    need(not guard["label_read_attempts"], "Label access")
    data = dict(row,second=tag(second) if second else None, prior=second in start,
                available=second in later, failed=any(bool(s["error"]) for s in reads),
                usable_second=len(valid)>=2)
    return data, case, before, valid, states, omitted


def grade(session, event, panel):
    from evaluation import (agent_trajectory, evaluate_trajectory, load_ground_truth,
                            load_process_annotation, prediction_scores)
    data,case,before,reads,states,omitted = session
    p = REPO/"process-label/boutique"/case[0]
    label = load_ground_truth(p,case[1])
    ann = load_process_annotation(p,case[1])

    def joint(state):
        return any(prediction_scores([dict(fault_object=x.partition("@")[2],
                                           root_cause=x.partition("@")[0])],label)["JRA"] for x in state)

    def evidence(steps):
        result = evaluate_trajectory(ann,agent_trajectory(dict(steps=steps)))
        return set(result.established_ids)-set(result.manual_review_milestones)

    start = evidence(before)
    one = evidence(before+reads[:1])
    need(data["first"]==event["proposed"] and len(one-start)==event["target"], "Wrong first gain")
    flags = list(map(joint,states))
    second = len(flags)>2 and flags[2] and not any(flags[:2])
    unlock = data["available"] and not data["prior"] and data["usable_second"]
    return dict(data, terminal=event["outcome"]=="submit", known_group=data["group"] in panel,
                goal=event["goals"], first_gain=len(one-start),
                further_gain=len(evidence(before+reads[:2])-one),
                joint=flags, without_first=joint(omitted) if len(flags)>2 else None,
                unlocked=unlock, dependent=unlock and second and not joint(omitted))


def main():
    refs = fixture.read(BASE/"experiments/results/STATE_GUIDANCE.json")["traces"]
    sessions = []
    with TemporaryDirectory() as d:
        root = Path(d)
        _, records = stage(root)
        with engine(REPO) as rt, patch("native_treatment.engine", lambda root:nullcontext(rt)):
            for rec,ref in zip(records,refs,strict=True):
                sessions.extend(predict(rec,root/str(ref["trace"]),ref))
            need(len(refs)==139 and sum(len(r["rows"]) for r in refs)==909 and len(sessions)==88,
                 "Unexpected source panel")
            predictions = sha(encode([(r,k) for r,_,_,_,k in sessions]))
            rules = rt.component.load_rules()
            probes = [probe(s,rt,rules) for s in sessions]
    frozen = sha(encode([(data,case,reads,states,omitted) for data,case,_,reads,states,omitted in probes]))
    history = fixture.read(BASE/"experiments/results/SYMPTOM_HISTORY102.json")["rows"]
    events = {(r["trace"],e["request"]):e for r in history for e in r["events"]}
    need(list(events)==[(r["trace"],r["request"]) for r,*_ in probes],"Offer drift")
    known = {r["group"] for r in history if any(e["outcome"]=="submit" for e in r["events"])}
    rows = [grade(probe,events[k],known) for probe,k in zip(probes,events,strict=True)]
    return dict(predictions=predictions,frozen=frozen,rows=rows)


if __name__=="__main__":
    with redirect_stdout(StringIO()):
        result = main()
    print("SEAL",result["predictions"],result["frozen"])
    for r in result["rows"]:
        print("ROW103",encode(r))
