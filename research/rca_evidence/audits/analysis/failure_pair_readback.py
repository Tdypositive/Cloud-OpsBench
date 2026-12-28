"""Read-only accounting of completed model turns after scoring, with no raw exports."""
import json
import os
from pathlib import Path
from hashlib import sha256
from tempfile import TemporaryDirectory
import sys
from route_paid_readback import read, safe, signature, typ
import route_paid_readback as audit


def describe(folder,case,arm):
    result = read(folder/"result.json")
    steps = read(folder/"trace.json")["steps"]
    journal = [json.loads(x) for x in (folder/"model.jsonl").read_text().splitlines() if x]
    online = result.get("online_evidence") or {}
    frames = online.get("frames", [])
    actions = online.get("state", {}).get("A", [])
    if arm=="native_cdea":
        assert len(steps)==len(frames)
    used = set()
    prefix = 0
    rows = []
    assert len(steps)==len(journal)
    for i,(step,request) in enumerate(zip(steps,journal,strict=True),1):
        assert sha256(request["prompt"].encode()).hexdigest()==request["prompt_sha256"]
        args = step.get("action_input") or {}
        tool = step["action_name"]
        sig = signature(tool,args) if isinstance(args,dict) else None
        info = dict(turn=i,tool=safe(tool),resource=typ(args) if isinstance(args,dict) else None,
                    tokens=request["usage"]["total_tokens"],input=request["usage"]["prompt_tokens"],
                    repeat=bool(sig and sig in used and step["action_type"]=="tool"))
        if sig:
            used.add(sig)
        if frames:
            frame = frames[i-1]
            assert frame["projection"] in request["prompt"]
            new=actions[prefix:frame["prefix"]]
            prefix=frame["prefix"]
            info.update(mode=safe(frame["mode"]),options=frame["options"],
                        changes=[[a["ref"],safe(a["delta"]["kind"]),
                                  sorted({r["condition"] for r in a["effect"]["attributed"]})] for a in new])
        rows.append(info)
    print("TURN_SUMMARY "+json.dumps(dict(case=case,arm=arm,rounds=rows,
          types=[safe(p["root_cause"]) for p in result.get("predictions",[])[:3]])),flush=True)


def main():
    audit.SEALED_SHA="94dad6bc4f81202fd96f3c23dfcc26b28dc6a1ab7d8c047484752070ad90bdbf"
    with TemporaryDirectory() as tmp:
        root=audit.unpack(Path(sys.argv[1]),Path(tmp),os.environ.pop("RCA_TRACE_ARCHIVE_PASSPHRASE"))
        plan=read(root/"plan.json")
        assert plan["plan_id"]=="249fa654cb4ead07b9f3686c912f02cf995052cca7ed3f19e16f86bb45adda64" and plan["code_revision"]=="c948df53bb29b5d779a59259ce2ca8e0a9124c04"
        for assignment in plan["assignments"]:
            case=assignment["case"]
            for arm in assignment["arms"]:
                describe(root/case/arm,case,arm)


if __name__=="__main__":
    try:
        main()
    except Exception as exc:
        import traceback
        for frame in traceback.extract_tb(exc.__traceback__):
            print(Path(frame.filename).name,frame.lineno)
        sys.exit("Readback error: "+type(exc).__name__)
