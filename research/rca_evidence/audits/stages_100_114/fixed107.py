"""CDEA-03.2. Native snapshot replay under a fixed action script, never a model outcome."""
from collections import Counter
from contextlib import nullcontext, redirect_stdout
from io import StringIO
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace as NS
from unittest.mock import patch

import block_models88  # noqa: F401
import tiktoken
from cdea_supplement import MARKER, POLICY, SELECTIVE_POLICY, canonical
from cdea_lifecycle import OnlineGapHistory
from replay_priority105 import REPO, fixture, stage, engine, need, sha, encode, replay, trajectory
from replay98 import bound, PlacementLedger, registry

ARMS = ("v3", "direct", "selective")


def capture(frames):
    """Passive recorder. Capture all candidates, including those outside scoped tracking."""
    observe = OnlineGapHistory.observe

    def record(history, ledger, registry, **kwargs):
        observe(history, ledger, registry, **kwargs)
        names = set(bound(ledger))
        proofs = {c.identity: {k: sorted(info["conditions"][k].get("positive", []))
                               for k in "BM"} for c, info in ledger.evaluated
                  if c.identity in names}
        frames.append((ledger.entries[-1]["step"], proofs))
    return patch.object(OnlineGapHistory, "observe", record)


def scripted(rec, base, path, arm):
    # Only the fixture sees the pre-recorded script. Never provide the next
    # action to the planner. Even Submit is fixed and is never graded as new.
    sent = []

    def respond(**kw):
        i = len(sent)
        sent.append(kw["messages"][0]["content"])
        return NS(choices=[NS(message=NS(content=base[i]["raw_model_output"]), finish_reason="stop")],
                  usage=NS(prompt_tokens=10, completion_tokens=5,
                           model_dump=lambda **kw: dict(prompt_tokens=10, completion_tokens=5)),
                  model="fixture", id=str(i))

    case = "boutique/" + "/".join(rec[1])
    with fixture.metadata_canary(REPO/"benchmark"/case) as audit:
        sdk = NS(chat=NS(completions=NS(create=fixture.guarded_completion(respond, audit))))
        result = fixture.execute(REPO, case, path, cdea=True, asrs=False, settings=fixture.SETTINGS,
                                 model="fixture", temperature=0, qwen=False, sdk=sdk,
                                 evidence_guidance=True, address_guidance=True, gap_lifecycle=True,
                                 supplemental_checks=True, selective_supplement=arm=="selective")
    fixture.verify_isolation(audit)
    steps = fixture.read(path/"trace.json")["steps"]
    need(result["supplement_version"] == (POLICY if arm=="direct" else SELECTIVE_POLICY), "Policy")
    need(not result["budget_blocked_supplements"] and not result["budget_blocked_native_attempts"],
         "Censored sequence")
    need(not fixture.read(path/"reviews.json") and steps[-1]["action_type"]=="submit", "Stop drift")
    need(len(steps)==len(sent)==len(base)==result["model_calls"], "Script drift")
    need([s["prompt"] for s in steps]==sent, "SDK drift")
    for a,b in zip(base, steps, strict=True):
        need(fixture.signature(a)==fixture.signature(b) and
             a["raw_model_output"]==b["raw_model_output"], "Fixed native action or receipt changed")
    return steps, result


def check_delivery(base, steps, obs, tok):
    packets, totals = [], Counter()
    extra = {abs(r["step"]): r for r in obs if r["step"]<0}
    for i, (a,b) in enumerate(zip(base,steps,strict=True)):
        if i in extra:
            r = extra[i]
            packets.append(dict(ref=-i, after_native=i, **{k:r[k] for k in
                                ("tool","arguments","status","error","observation")}))
        old, msg = a["prompt"], b["prompt"]
        if not packets:
            need(old == msg and MARKER not in msg, "Premature prompt change")
            continue
        head, sep, suffix = msg.partition(MARKER)
        need(sep and suffix.endswith(fixture.REMINDER) and
             json.loads(suffix.removesuffix(fixture.REMINDER)) == packets, "Receipt drift")
        if len(packets)==1 and i in extra:
            need(head+fixture.REMINDER==old, "First delivery changed native context")
        totals.update(deliveries=1, receipt_copies=len(packets),
                      proxy_tokens=len(tok.encode_ordinary(msg))-len(tok.encode_ordinary(old)),
                      other_prompt_changes=int(head+fixture.REMINDER!=old))
    need(len(extra)==len(packets), "Undelivered receipt")
    return totals


def inspect_reads(obs, events, history, case, ns):
    """Post-run only. A resolved target is weaker than a change in joint support."""
    state, stats = {}, Counter()
    reg = registry(case)
    actions = [canonical(r["tool"],r["arguments"],reg,ns) for r in obs]
    for i,frame in enumerate(history["frames"]):
        ref = frame["step"]
        previous = state.copy()
        for r in frame["changes"]:
            state[r["candidate"],tuple(r["scope"]),r["axis"]] = r
        if ref>=0:
            continue
        need(actions[i] and actions[i] not in actions[:i], "Repeated supplement")
        decided = {k for k,r in state.items() if r["status"]=="resolved" and ref in r["refs"]
                   and previous.get(k,{}).get("verdict")!=r["verdict"]}
        split = any(any(other!=c and scope==sc and axis==ax and r["status"]=="resolved"
                        and r["verdict"]!=state[c,scope,axis]["verdict"]
                        for (other,sc,ax),r in state.items()) for c,scope,axis in decided)
        unlock = any(r["status"]=="actionable" and previous.get(k,{}).get("status")=="blocked"
                     and any(w["basis"]==ref for w in r["checks"]) for k,r in state.items())
        stats.update(split=int(split), unlock=int(unlock), no_decision=int(not decided),
                     later_native_duplicate=int(any(actions[j]==actions[i] and obs[j]["step"]>0
                                                    for j in range(i+1,len(obs)))))
    for e in events:
        if e["charged"]:
            stats.update("target_"+k for k in {r["axis"] for r in e["targets"]})
    return stats


def first_only(item, rt, ns):
    """Remove later supplements, replaying the same raw native returns without re-planning."""
    if item.stats["extras"]<2:
        return item.frames
    ledger = PlacementLedger(ns,rt.component,rt.component.load_rules())
    seen, frames = False, []
    for r in item.obs:
        ref = r["step"]
        if ref<0 and seen:
            continue
        seen |= ref<0
        ledger.append(NS(step_id=ref,action_type="tool",action_name=r["tool"],prompt="",
                         action_input=r["arguments"],observation=r["observation"],error=r["error"]))
        frames.append((ref,dict.fromkeys(bound(ledger), {"B":[],"M":[]})))
    return frames


def collect(rec, ref, path, tok, rt):
    frames = []
    with capture(frames):
        info, base = replay(rec, path/"v3", False)
    need([sha(s["prompt"]) for s in base]==[r["a"] for r in ref["rows"]], "v3 prompt drift")
    strict = rec[-1]=="exact_receipt" and not info["drift"] and not any(
        s.get("error") for s in trajectory(base))
    need(strict == ref["exact"], "Cohort drift")
    sample = NS(trace=ref["trace"], case=rec[1], draft=rec[3][:1], strict=strict, n=len(base),
                native=len(trajectory(base)), arms={})
    if not strict:
        return sample
    ns = fixture.read(rec[0])["metadata"]["namespace"]
    original = fixture.read(path/"v3/observations.json")
    for arm in ARMS:
        folder = path/arm
        stats = Counter()
        history = fixture.read(folder/"gap_history.json") if arm=="v3" else None
        if arm!="v3":
            frames = []
            with capture(frames):
                steps, result = scripted(rec,base,folder,arm)
            events = fixture.read(folder/"supplement.json")
            obs = fixture.read(folder/"observations.json")
            added = [e for e in events if e["charged"]]
            need([r for r in obs if r["step"]>0]==original, "Native receipt loss")
            need([e["native"] for e in events]==[r["step"] for r in original], "Parent drift")
            need([e["ref"] for e in added]==[r["step"] for r in obs if r["step"]<0], "Extra drift")
            need(result["tools"]==len(obs)==sample.native+len(added) and
                 len(added)==result["supplemental_reads"], "Accounting drift")
            history = fixture.read(folder/"gap_history.json")
            stats.update(inspect_reads(obs, events, history, rec[1], ns))
            stats.update(check_delivery(base,steps,obs,tok))
            stats.update(extras=len(added), failed=sum(e["reason"]!="observed" for e in added),
                         resolved=sum(len(e["resolved"]) for e in added),
                         no_target_closure=sum(not e["resolved"] for e in added),
                         vetoes=sum(e["reason"]=="no_grounded_joint_or_link_change" for e in events))
        else:
            obs = original
        need([k for k,_ in frames]==[r["step"] for r in obs], "Unaligned state")
        current = {(r["candidate"],tuple(r["scope"]),r["axis"]):r for r in history["current"]}
        sample.arms[arm] = NS(stats=stats, frames=frames, obs=obs, current=current)
    sample.first = first_only(sample.arms["direct"], rt, ns)
    return sample


def timeline(frames):
    """One state per native tool, after its optional read. Keep original parent IDs."""
    out = {}
    for ref, data in frames:
        if ref<0:
            need(out and next(reversed(out))==-ref and out[-ref][0]>0, "Bad attachment")
        else:
            need(ref>max(out,default=0), "Bad ordering")
        out[abs(ref)] = (ref,data)
    return out


def delta(base, trial, correct):
    old, new = timeline(base), timeline(trial)
    need(list(old)==list(new), "Unpaired tools")
    hits = [k for k in new if any(map(correct,new[k][1])) and not any(map(correct,old[k][1]))]
    losses = [k for k in new if any(map(correct,old[k][1])) and not any(map(correct,new[k][1]))]
    k = next(reversed(new),None)
    a,b = (old[k][1],new[k][1]) if k else ({},{})
    extra = set(b)-set(a)
    flags = dict(joint=int(any(map(correct,b))), gain=int(k in hits), loss=int(k in losses),
                 temporary_gain=int(bool(hits) and k not in hits), ever_loss=int(bool(losses)),
                 changed=int(set(a)!=set(b)), new_wrong=int(any(not correct(x) for x in extra)),
                 mixed=int(any(map(correct,b)) and any(not correct(x) for x in b)))
    if k in hits:
        # A later native receipt may establish support just BEFORE another supplement.
        first = next(ref for ref,data in trial if abs(ref)==hits[0] and any(map(correct,data)))
        flags["immediate" if first<0 else "delayed"] = 1
        flags["early_B_later_M"] = int(any(correct(x) and any(
            r<0 and r in b[x]["M"] and m>abs(r) for r in b[x]["B"] for m in b[x]["M"]) for x in extra))
    return flags, hits[:1]


def grade(s):
    from evaluation import (agent_trajectory, evaluate_trajectory, load_ground_truth,
                            load_process_annotation, prediction_scores)
    folder = REPO/"process-label/boutique"/s.case[0]
    label = load_ground_truth(folder,s.case[1])
    ann = load_process_annotation(folder,s.case[1])

    def correct(name):
        cause, sep, obj = name.partition("@")
        return bool(sep and prediction_scores([dict(root_cause=cause,fault_object=obj)],label)["JRA"])

    def auto(obs):
        seq = [dict(step_id=i, action_type="tool", action_name=r["tool"], action_input=r["arguments"],
                    observation=r["observation"], error=r["error"]) for i,r in enumerate(obs,1)]
        ev = evaluate_trajectory(ann, agent_trajectory(dict(steps=seq)))
        return set(ev.established_ids)-set(ev.manual_review_milestones)

    baseline = s.arms["v3"]
    initial = auto(baseline.obs)
    row = dict(trace=s.trace, native=s.native, draft_correct=bool(prediction_scores(s.draft,label)["JRA"]))
    first_flags,_ = delta(baseline.frames,s.first,correct)
    row["first_only_gain"] = first_flags["gain"]
    for arm,item in s.arms.items():
        flags, first = delta(baseline.frames,item.frames,correct)
        flags["unknown_M_to_joint"] = int(flags["gain"] and any(
            axis=="M" and r["verdict"]=="supported" and r["status"]=="resolved" and correct(c)
            and baseline.current.get((c,scope,axis),{}).get("verdict")=="unknown"
            and any(ref<0 and ref in r["refs"] for ref in
                    item.current.get((c,scope,"B"),{}).get("refs",[]))
            and c in item.frames[-1][1] for (c,scope,axis),r in item.current.items()))
        after = auto(item.obs)
        row[arm] = dict(item.stats, **flags, auto_plus=len(after-initial), auto_minus=len(initial-after),
                        parents=[-r for r,_ in item.frames if r<0], first_gain=first)
    return row


def summarize(samples):
    strict = [s for s in samples if s.strict]
    rows = [grade(s) for s in strict]
    totals = {}
    for arm in ARMS:
        counts = Counter()
        for r in rows:
            data = r[arm]
            counts.update({k:v for k,v in data.items() if type(v)==int})
            counts.update(triggered=int(bool(data["parents"])), tools=r["native"]+len(data["parents"]),
                          gain_wrong_draft=data["gain"]*int(not r["draft_correct"]))
        counts["gain_cases"] = len({tuple(s.case) for s,r in zip(strict,rows) if r[arm]["gain"]})
        totals[arm] = dict(counts)
    excluded = [dict(trace=s.trace, native=s.native, requests=s.n) for s in samples if not s.strict]
    ablation = dict(gained=sum(r["first_only_gain"] for r in rows),
                    only_with_followup=[r["trace"] for r in rows
                                        if r["direct"]["gain"] and not r["first_only_gain"]],
                    only_without_followup=[r["trace"] for r in rows
                                           if not r["direct"]["gain"] and r["first_only_gain"]])
    return dict(first_only=ablation,traces=len(samples), requests=sum(s.n for s in samples), strict=len(rows),
                cases=len({tuple(s.case) for s in strict}), non_strict=excluded,
                native=sum(s.native for s in strict), arms=totals, rows=rows)


def main():
    tok = tiktoken.get_encoding("cl100k_base")
    refs = fixture.read(REPO/"research/rca_evidence/experiments/results/STATE_GUIDANCE.json")["traces"]
    with TemporaryDirectory() as tmp, redirect_stdout(StringIO()):
        root = Path(tmp)
        _, records = stage(root)
        with engine(REPO) as rt, patch("native_treatment.engine",lambda root:nullcontext(rt)):
            samples = [collect(rec,ref,root/str(ref["trace"]),tok,rt)
                       for rec,ref in zip(records,refs,strict=True)]
        need(len(samples)==139 and sum(s.n for s in samples)==909 and
             sum(s.strict for s in samples)==136 and sum(s.native for s in samples if s.strict)==620,
             "Frozen controls changed")
        result = summarize(samples)
    print(encode(result))


if __name__ == "__main__":
    main()
