"""Replay archived replies up to the first changed request. Never synthesize the next reply."""
from contextlib import redirect_stdout,redirect_stderr
from hashlib import sha256
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace as NS
import sys

from native_main_experiment import ROOT
from native_treatment import execute
from shared_output_protocol import AUTO_MARKER


class Boundary(BaseException):
    pass


def run(plan,base,case,mode):
    path=base/case/"native_cdea"
    journal=[json.loads(s) for s in (path/"model.jsonl").read_text().splitlines()]
    metrics={"mode":mode,"matched":0}
    def reply(**kwargs):
        r=journal[metrics["matched"]]
        p=kwargs["messages"][0]["content"]
        original=r["prompt"]
        assert sha256(original.encode()).hexdigest()==r["prompt_sha256"]
        if original!=p:
            def files(text):
                if AUTO_MARKER not in text:
                    return []
                return [x for x in json.loads(text.rsplit(AUTO_MARKER,1)[1]) if x["tool"]=="GetSourceCode"]
            before,after=files(original),files(p)
            metrics.update(first_change=metrics["matched"]+1,old_files=len(before),
                           new_files=len(after),saved_chars=len(original)-len(p),
                           subset=all(x in before for x in after))
            raise Boundary()
        metrics["matched"]+=1
        if r.get("status")!="received":
            metrics["no_reply"]=True
            raise Boundary()
        return NS(id=r["response_id"],model=r["model"],usage=NS(model_dump=lambda **kw:r["usage"]),
                  choices=[NS(finish_reason=r["finish_reason"],message=NS(content=r["text"]))])
    sdk=NS(chat=NS(completions=NS(create=reply)))
    with TemporaryDirectory() as tmp, (Path(tmp)/"log").open("w") as f, redirect_stdout(f),redirect_stderr(f):
        try:
            execute(ROOT,case,Path(tmp)/"result",cdea=True,asrs=False,settings=plan["settings"],
                    model=plan["model"],temperature=plan["temperature"],qwen=plan["qwen"],
                    sdk=sdk,shared_output_protocol=True,stateful_cdea=True,source_batch_pause=mode)
        except Boundary:
            pass
    if mode is None:
        assert metrics["matched"]==len(journal),metrics
    return metrics


if __name__=="__main__":
    base=Path(sys.argv[1])
    plan=json.loads((base/"plan.json").read_text())
    assert plan["plan_id"]=="1eb375b6c9bc973906203b65a6388ce0f5a8c76a27b2a122fead72b180bc5d75"
    for row in plan["assignments"]:
        case=row["case"]
        for mode in (None,"one_file","polling"):
            print("REPLAY",case,json.dumps(run(plan,base,case,mode)))
