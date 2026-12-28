"""Replay only byte-matched diagnostic prefixes. Never dispatch a provider request."""
from contextlib import redirect_stdout, redirect_stderr
from hashlib import sha256
from io import StringIO
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace as NS
import json
import sys
import tarfile
from native_baseline import ROOT
from native_treatment import execute


class Boundary(BaseException):
    pass


def replay(source, plan, case):
    base = "diagnoses/" + case + "/native_cdea/"
    replies = [json.loads(line) for line in source.extractfile(base+"model.jsonl")]
    matched = []
    changes = []

    def fixed(**wire):
        i = len(matched)
        p = wire["messages"][0]["content"]
        row = replies[i]
        if sha256(p.encode()).hexdigest() != row["prompt_sha256"]:
            marker = ',"stalled_read_feedback":'
            if marker not in p:
                changes.append(dict(step=i+1, unexpected=True))
                raise Boundary
            start = p.index(marker)
            payload, size = json.JSONDecoder().raw_decode(p[start+len(marker):])
            restored = p[:start] + p[start+len(marker)+size:]
            changes.append(dict(step=i+1, refs=[a["step"] for a in payload["checks"]],
                                added=len(p)-len(restored),
                                exact=sha256(restored.encode()).hexdigest()==row["prompt_sha256"]))
            raise Boundary
        matched.append(i)
        return NS(id=row["response_id"], model=row["model"], usage=NS(model_dump=lambda **_: row["usage"]),
                  choices=[NS(finish_reason=row["finish_reason"], message=NS(content=row["text"]))])

    with TemporaryDirectory() as tmp, redirect_stdout(StringIO()), redirect_stderr(StringIO()):
        try:
            execute(ROOT, case, Path(tmp)/"run", cdea=True, asrs=False, settings=plan["settings"],
                    model=plan["model"], temperature=plan["temperature"], qwen=plan["qwen"],
                    sdk=NS(chat=NS(completions=NS(create=fixed))),
                    shared_output_protocol=plan["shared_output_protocol"], stateful_cdea=True)
        except Boundary:
            pass
    print("PREFIX",case,len(matched),len(replies),changes,flush=True)
    assert (changes and changes[0].get("exact")) or (not changes and len(matched)==len(replies))
    return bool(changes)


with tarfile.open(sys.argv[1]) as archive:
    plan = json.load(archive.extractfile("diagnoses/plan.json"))
    assert plan["plan_id"] == "6d2d156c8bacef1b7160f072d9391151fda4b12de1170898ba893c4c035dfdf9"
    changed = [replay(archive, plan, item["case"]) for item in plan["assignments"]]
    assert any(changed)
