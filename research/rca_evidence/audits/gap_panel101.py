"""Build 10 paired prefixes. No SDK access. Register only via the owner-scoped workflow."""
from contextlib import nullcontext, redirect_stdout
from functools import partial
from io import StringIO
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch
import json

from branch_ledger import digest, need
from overnight_budget import MODEL
from replay100 import REPO, BASE, stage, play, fixture, engine, sha

LIMIT = 2_000_000
COUNT = 40
FROZEN = "3091ef21a6c6ae22626c75d5a2ee129e8e51fe121da829b5fc67527f579c1758"
STRATA = ("service_impact", "independent_state", "shared_binding", "coverage", "no_update")


def select(traces, paired):
    panel, used = [], set()
    for goal in STRATA:
        eligible = []
        for r, extra in zip(traces,paired,strict=True):
            need(r["trace"]==extra["trace"] and r["group"]==extra["group"],"Wrong pairing")
            if not r["exact"] or r["short"]:
                continue
            if goal=="no_update":
                rows = [dict(row,b=row["a"]) for row in r["rows"]
                        if row["reason"]=="no_update" and row["v3"]=="no_admissible_check"]
            else:
                rows = [item for item in extra["notes"] if item["goal"]==goal]
            if rows:
                x=rows[0]
                eligible.append((sha("gap-101.4-v1/"+x["a"]),r["trace"],r["group"],x))
        picked=0
        for token,trace,group,s in sorted(eligible):
            if group in used:
                continue
            used.add(group)
            panel.append(dict(trace=trace,group=group,request=s["request"],kind=goal,
                              a=s["a"],b=s["b"],refs=s["refs"]))
            picked += 1
            if picked==2:
                break
        need(picked==2,"Incomplete stratum")
    return sorted(panel,key=lambda r:sha("gap-101-order/"+r["a"]))


def order(panel):
    return [(j, i, arm) for j in range(2) for i in range(len(panel))
            for arm in ("ab" if (j+i)%2 == 0 else "ba")]


def inputs(_=None):
    panel = select(fixture.read(BASE/"experiments/results/STATE_GUIDANCE.json")["traces"],
                   fixture.read(BASE/"experiments/results/GAP_PAIRS101.json")["rows"])
    cache = {}
    with TemporaryDirectory() as tmp, redirect_stdout(StringIO()):
        root=Path(tmp)
        _, records=stage(root)
        with engine(REPO) as rt, patch("native_treatment.engine",lambda root:nullcontext(rt)):
            for i,row in enumerate(panel):
                rec = records[row["trace"]-1]
                row["case"]=rec[1]
                for arm in "ab":
                    work=root/str(i)/arm
                    with patch.object(fixture,"execute",partial(fixture.execute,decision_gap=arm=="b")):
                        _,info,steps=play(rec,work)
                    n=row["request"]
                    need(not info["drift"] and not info["short"],"Unverified prefix")
                    prompt=steps[n-1]["prompt"]
                    need(sha(prompt)==row[arm],"Unverified model input")
                    cache[i,arm]=prompt
                    if arm=="a":
                        row["prefix"]=steps[:n-1]
                        row["advice"]=fixture.read(work/"advice.json")[n-2]["packet"]
                need((row["advice"] or {}).get("goals",[])==([] if row["kind"]=="no_update" else [row["kind"]]),
                     "Unmatched v3 goal")
                need((row["a"]==row["b"]) == (row["kind"]=="no_update"),"Control mismatch")
    need(len({tuple(r["case"]) for r in panel})==10,"Repeated case")
    bank, payloads=[],[]
    for pos,(rep,i,arm) in enumerate(order(panel)):
        prompt=cache[i,arm]
        bank.append((sha(prompt),prompt))
        # Pre-registered trial IDs distinguish paid replications in the ledger.
        # They never enter messages, sampling settings, or the model-visible body.
        payloads.append(dict(model=MODEL,messages=[dict(role="user",content=prompt)],
                             max_tokens=4096,temperature=0,
                             extra_headers={"X-Client-Request-Id":sha(f"gap101.4/{pos}/{sha(prompt)}")[:32]}))
    return panel, bank, payloads


def fingerprint(payloads):
    return digest(dict(schema=1,domain="fixed",payload_sha256=list(map(digest,payloads))))


if __name__=="__main__":
    panel,bank,payloads=inputs()
    need(fingerprint(payloads)==FROZEN and len(payloads)==COUNT and
         len(set(map(digest,payloads)))==COUNT,"Invalid decision panel")
    print("Reproduced 10 pairs, two crossed rounds, no live requests", FROZEN)
