"""Shadow prompt rendering. No mutation of the diagnostic ledger or ASRS packet."""
from collections import Counter
from functools import lru_cache
from hashlib import sha256
import json
import os
from pathlib import Path
import subprocess
import sys

from shared_output_protocol import AUTO_MARKER
from source_polling import locations
from source_delivery_audit import read, summarize

MODES=("layout","excerpt")
NOTICE="\nRepeated Go sources marked as views may omit comments or bodies. Positions use original lines. Omission never rules out a cause.\n"
OLD="The complete automatic observations below are already acquired evidence."


def encode(x):
    return json.dumps(x,ensure_ascii=False,separators=(",",":"))


@lru_cache(maxsize=256)
def parse(raw):
    binary=Path(os.environ["GO_VIEW_EXE"]).resolve()
    return json.loads(subprocess.run([str(binary)],input=json.dumps(raw).encode(),
                      stdout=subprocess.PIPE,check=True,timeout=10).stdout)


def project(row,mode):
    raw=row["observation"]
    if not row["arguments"]["file_path"].endswith(".go") or not raw or len(raw)>120000:
        return row
    view=parse(raw)[MODES.index(mode)]
    if not view["Valid"] or view["Text"]==raw:
        return row
    def spans(text):
        return locations(dict(text=text,path=row["arguments"]["file_path"],ref=row["ref"]))
    if spans(raw)!=spans(view["Text"]):
        return row
    meta=dict(kind=mode,sha256=sha256(raw.encode()).hexdigest())
    if view["Hidden"]:
        meta["omitted_lines"]=view["Hidden"]
    out=dict(row,observation=view["Text"],source_view=meta)
    return out if len(encode(out))<len(encode(row)) else row


def restore(view,rows):
    if "source_view" not in view:
        return view
    record=rows[view["ref"]]
    assert record["tool"]==view["tool"]=="GetSourceCode" and record["arguments"]==view["arguments"]
    raw=record["observation"]
    assert sha256(raw.encode()).hexdigest()==record["observation_sha256"]==view["source_view"]["sha256"]
    full=dict(view,observation=raw)
    del full["source_view"]
    assert project(full,view["source_view"]["kind"])==view
    return full


def replay(prompts,receipts,mode):
    rows={r["step"]:r for r in receipts}
    assert len(rows)==len(receipts)
    seen=set()
    counts=Counter()
    for prompt in prompts:
        counts["original"]+=len(prompt)
        if AUTO_MARKER not in prompt:
            continue
        prefix,tail=prompt.rsplit(AUTO_MARKER,1)
        items=json.loads(tail)
        assert encode(items)==tail
        changed=[]
        ids=set()
        for item in items:
            ref=item["ref"]
            assert ref not in ids
            ids.add(ref)
            new=item
            if item["tool"]=="GetSourceCode":
                record=rows[ref]
                assert record["arguments"]==item["arguments"] and record["tool"]==item["tool"]
                assert sha256(item["observation"].encode()).hexdigest()==record["observation_sha256"]
                if (ref in seen and record["status"]=="observed" and not record["error"]
                    and all(r["status"]=="observed" and not r["error"] and
                            r["observation_sha256"]==record["observation_sha256"]
                            for r in receipts if r["tool"]==item["tool"] and r["arguments"]==item["arguments"])):
                    new=project(item,mode)
            changed.append(new)
        seen.update(ids)
        if changed==items or prefix.count(OLD)!=1:
            continue
        candidate=prefix.replace(OLD,NOTICE)+AUTO_MARKER+encode(changed)
        if len(candidate)>=len(prompt):
            continue
        restored=[restore(v,rows) for v in json.loads(candidate.rsplit(AUTO_MARKER,1)[1])]
        assert encode(restored)==tail
        counts["saved"]+=len(prompt)-len(candidate)
        counts["requests"]+=1
        counts["restored"]+=sum("source_view" in v for v in changed)
        counts["bodies_hidden"]+=sum(len(v.get("source_view",{}).get("omitted_lines",[])) for v in changed)
    return counts


def run(root):
    plan=read(root/"plan.json")
    assert plan["plan_id"]=="1eb375b6c9bc973906203b65a6388ce0f5a8c76a27b2a122fead72b180bc5d75"
    for row in plan["assignments"]:
        for arm in row["arms"]:
            p=root/row["case"]/arm
            if not (p/"observations.json").exists():
                continue
            receipts=read(p/"observations.json")
            journal=[json.loads(s) for s in (p/"model.jsonl").read_text().splitlines()]
            hashes={r["prompt_sha256"] for r in journal if r["status"]=="received"}
            prompts=[s["prompt"] for s in read(p/"trace.json")["steps"]
                     if sha256((s.get("prompt") or "").encode()).hexdigest() in hashes]
            metrics={mode:replay(prompts,receipts,mode) for mode in MODES}
            original=summarize(p)
            assert all(t["original"]==original["diagnostic_chars"] for t in metrics.values())
            print("VIEW",row["case"],arm,json.dumps(metrics),"verified_stops",original["verified_stops"])


if __name__=="__main__":
    run(Path(sys.argv[1]))
