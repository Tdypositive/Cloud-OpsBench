"""Compare full request histories, logging no prompts, names, arguments or labels."""
from collections import Counter
from unittest.mock import patch
import json

import adaptive_intervention as control
from native_cdea_acquisition import NativeCDEA
from native_progress import NativeProgress
from question_value import observe, changed_histories
from semantic_fact_shadow import SemanticShadow


def collect(*args):
    frames = []
    ordinary = control.run_ordinary_acquisition
    capture = SemanticShadow.capture
    progress = NativeProgress.update
    agent = None
    count = 0

    def trace(acquisition, history, remaining, decision):
        nonlocal agent
        agent = acquisition
        frames.append(dict(native=history[-1].action_name if history else "initial",
                           mode=decision["reason"], progress=[], events=[]))
        return ordinary(acquisition, history, remaining, decision)

    def update(self, *a, **kw):
        result = progress(self, *a, **kw)
        if result:
            frames[-1]["progress"].append(result)
        return result

    def view(self, step_id, prompt, ledger, *a, **kw):
        nonlocal count
        assert agent.ledger is ledger
        row = frames[-1]
        for r in agent.records[count:]:
            read = r.get("read") or {}
            receipt = read.get("receipt") or {}
            row["events"].append((r.get("trigger","ordinary"), r.get("status"), receipt.get("tool")))
        count = len(agent.records)
        row["open"] = {c.identity for c, info in ledger.evaluated
                       if "B" in info.get("next_check_obligations", [])}
        row["bound"] = {h for h, v in ledger.state["V"].items() if v["B"] == "supported"}
        row["present"] = set(ledger.state["V"])
        return capture(self, step_id, prompt, ledger, *a, **kw)

    with patch.object(control,"run_ordinary_acquisition",trace), patch.object(
            NativeProgress,"update",update), patch.object(SemanticShadow,"capture",view):
        # observe also instruments capture, delegating to the method installed above.
        prompts, _, frozen, snapshots = observe(*args)
    assert len(frames) == len(prompts)
    return frames, frozen, snapshots


def actions(snapshots):
    return Counter((s.action_name,json.dumps(s.action_input,sort_keys=True),s.observation)
                   for s in snapshots[-1][1] if s.step_id < 0)


def main():
    totals = Counter()
    for case, journal, on, off in changed_histories():
        left, frozen, a = collect(case,journal,True,on)
        right, _, b = collect(case,journal,False,off)
        x, y = actions(a), actions(b)
        for arm, delta in (("on",x-y),("off",y-x)):
            for (tool, _, _), n in delta.items():
                totals[arm+"_"+tool] += n
        for arm, own, other in (("on",left,right),("off",right,left)):
            def bound(rows):
                return set(frozen[2]).intersection(set().union(*(r["bound"] for r in rows)))
            extra = bound(own) - bound(other)
            if not extra:
                continue
            totals[arm+"_exclusive_candidates"] += len(extra)
            for i, (l,r) in enumerate(zip(left,right,strict=True)):
                def summary(item):
                    return {**{k:len(item[k]&extra) for k in ("open","present","bound")},
                            **{k:item[k] for k in ("native","mode","progress","events")}}
                print("PATH", i, json.dumps([summary(l),summary(r)], separators=(",",":")))
    print("PATH totals", json.dumps(totals, sort_keys=True))
    assert totals["off_exclusive_candidates"] == 2


if __name__ == "__main__":
    main()
