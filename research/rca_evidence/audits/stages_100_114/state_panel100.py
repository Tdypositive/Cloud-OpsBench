"""Build 10 paired prefixes. No SDK access. Register only via the owner-scoped workflow."""
from contextlib import nullcontext, redirect_stdout
from functools import partial
from io import StringIO
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch
import json

from branch_ledger import REPO as REPOSITORY, SELECT, RESERVE, approval, batch_id, digest, need
from blind_event_register import MODEL, stage as seal
from replay100 import REPO, BASE, stage, play, fixture, engine, sha

LIMIT = 2_000_000
COUNT = 40
FROZEN = "2e83ca87918ccba1bbb373f09480a062c956e7595cc1182d78b9f0a9fb0acd82"
STRATA = ("binding", "verdict", "comparison", "gap", "no_update")


def select(traces):
    panel, used = [], set()
    for reason in STRATA:
        eligible = []
        for r in traces:
            if not r["exact"] or r["short"]:
                continue
            for s in r["rows"]:
                if s["reason"] == reason and (reason != "no_update" or s["v3"] == "no_admissible_check"):
                    eligible.append((sha("state-100.2-v1/"+s["a"]),r["trace"],r["group"],s))
                    break
        picked = 0
        for token, trace, group, s in sorted(eligible):
            if group in used:
                continue
            used.add(group)
            panel.append(dict(trace=trace,group=group,request=s["request"],kind=reason,
                              a=s["a"], b=s["b"],refs=s["refs"]))
            picked += 1
            if picked == 2:
                break
        need(picked == 2,"Incomplete stratum")
    return sorted(panel, key=lambda r:sha("state-100-order/"+r["a"]))


def order(panel):
    return [(j, i, arm) for j in range(2) for i in range(len(panel))
            for arm in ("ab" if (j+i)%2 == 0 else "ba")]


def inputs(_=None):
    panel = select(fixture.read(BASE/"experiments/results/STATE_GUIDANCE.json")["traces"])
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
                    with patch.object(fixture,"execute",partial(fixture.execute,state_summary=arm=="b")):
                        _,info,steps=play(rec,work)
                    n=row["request"]
                    need(not info["drift"] and not info["short"],"Unverified prefix")
                    prompt=steps[n-1]["prompt"]
                    need(sha(prompt)==row[arm],"Unverified model input")
                    cache[i,arm]=prompt
                    if arm=="a":
                        row["prefix"]=steps[:n-1]
                        row["advice"]=fixture.read(work/"advice.json")[n-2]["packet"]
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
                             extra_headers={"X-Client-Request-Id":sha(f"state100.2/{pos}/{sha(prompt)}")[:32]}))
    return panel, bank, payloads


def fingerprint(payloads):
    return digest(dict(schema=1,domain="fixed",payload_sha256=list(map(digest,payloads))))


def documents(payloads,revision,encrypted_digest):
    study=fingerprint(payloads)
    slots=list(map(digest,payloads))
    need(study==FROZEN and len(slots)==len(set(slots))==COUNT,"Unexpected study")
    authority=dict(owner=SELECT,authority="specific-owner-grant",study=study,
        calls=COUNT,batch_cap=LIMIT,source_commit=revision,model=MODEL,
        scope="2026-12-28 phase 100.2 first batch only. Ten exposed fixed prefixes. "
              "Two planned A/B rounds with unique client request IDs, including silent controls. "
              "40 serial next decisions maximum, no retries, 2000000 tokens including reservations. "
              "At most one local snapshot read per decision. No phase 100.3.")
    grant=digest(authority)
    auth_id=digest(["owner-grant",grant])
    pid=batch_id(SELECT,auth_id,study)
    plan=dict(kind="fixed",plan_id=pid,study_id=study,phase="100.2",order="state-100-order/crossover",
              serial=True,retries=0,timeout_seconds=300,temperature=0,max_tokens=4096)
    a=dict(owner=SELECT,repo=REPOSITORY,plan=pid,source_commit=revision,auth_id=auth_id,
           calls=COUNT,batch_cap=LIMIT,reserve=RESERVE,kind="fixed",model=MODEL,
           timeout=300,study_id=study,plan_document_sha256=digest(plan),slots=slots,
           encrypted_input_sha256=encrypted_digest,output_handling="encrypted-new-run-only")
    reg=dict(approval_sha256=approval(a,SELECT,pid),auth_id=auth_id,
             authority=authority["authority"],reviewed_authority_ref=grant,
             calls=COUNT,batch_cap=LIMIT,source_commit=revision)
    return authority,plan,a,reg


if __name__=="__main__":
    seal(inputs,documents,"100.2")
