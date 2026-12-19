"""Offline private journal accounting. Emit counts and tool names only."""
from collections import Counter
from hashlib import sha256
import json
from pathlib import Path
import re
import sys


def summarize(path):
    journal=[json.loads(s) for s in (path/"model.jsonl").read_text().splitlines()]
    trace=json.loads((path/"trace.json").read_text())
    steps=trace["steps"]
    def safe(s):
        return s if isinstance(s,str) and re.fullmatch("[a-zA-Z_0-9]{1,60}",s) else "unknown"
    actions=[safe(step.get("action_name") or step["action_type"]) for step in steps]
    ledger=json.loads((path/"ledger.json").read_text()) if (path/"ledger.json").exists() else []
    automatic=Counter(safe(e["tool"]) for e in ledger if e["step"]<0)
    auto_order=[safe(e["tool"]) for e in ledger if e["step"]<0]
    hints=[]
    counts=Counter()
    kinds=Counter()
    per_call=[]
    for i,row in enumerate(journal,1):
        prompt=row["prompt"]
        assert sha256(prompt.encode()).hexdigest()==row["prompt_sha256"]
        if row.get("status")!="received":
            counts["unsettled_requests"]+=1
            continue
        usage=row["usage"]
        assert usage["total_tokens"]==usage["prompt_tokens"]+usage["completion_tokens"]
        for k in ("prompt_tokens","completion_tokens","total_tokens"):
            counts[k]+=usage[k]
        counts["reasoning"]+=usage["completion_tokens_details"]["reasoning_tokens"]
        kind=safe(row.get("request_kind"))
        kinds[kind]+=1
        per_call.append(usage["prompt_tokens"])
        if "clock_polling_review" in prompt:
            hints.append([i,kind,"partial_listing_not_execution_or_exclusion" in prompt])
    counts["ledger"]=counts["total_tokens"]+counts["reasoning"]
    return dict(counts=counts,requests=kinds,tools=actions,automatic=automatic,
                polling=hints,input_by_call=per_call,automatic_order=auto_order)


if __name__=="__main__":
    root=Path(sys.argv[1])
    plan=json.loads((root/"plan.json").read_text())
    assert plan["plan_id"]=="1eb375b6c9bc973906203b65a6388ce0f5a8c76a27b2a122fead72b180bc5d75"
    for row in plan["assignments"]:
        for arm in row["arms"]:
            path=root/row["case"]/arm
            if (path/"trace.json").exists():
                print("PROFILE",row["case"],arm,json.dumps(summarize(path)))
