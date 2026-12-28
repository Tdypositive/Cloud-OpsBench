"""Forensic readback of the one isolated interrupted R2 arm, no provider calls."""
from contextlib import redirect_stdout
from hashlib import sha256
import json
import os
from pathlib import Path, PurePosixPath
import subprocess
import sys
import tarfile
from tempfile import TemporaryDirectory
from types import SimpleNamespace as NS

import httpx
from openai import OpenAI

from asrs_stop import Action
from native_treatment import execute
from overnight_prefix_probe import ROOT,SETTINGS,install_denials,read
from route_cdea_live_guard import allow, Denied
from route_paid_readback import safe
from night_asrs_review_wire import normalize

PLAN="6a51d2fb91d2f0de93189cb6dd002025ec4d93d53a09b2559f707adac0262f94"
INTERRUPTED="3999667eadbb54c7d282da7facf0b684b8196dfdd44edb2747d284fe170953be"
COMPLETE="854b848a5ef8afc46c146f281585b7033cf6acf054d6fa638cf6b41ad1ac531b"
CASE="boutique/admission/12"
ARM="native_cdea_asrs"


def unpack(sealed, tmp, secret, pinned, n):
    assert sha256(sealed.read_bytes()).hexdigest()==pinned
    assert len(secret)>=16 and "\n" not in secret and "\r" not in secret
    tmp.mkdir(mode=0o700)
    archive=tmp/"trace.tar.gz"
    subprocess.run(["gpg","--homedir",str(tmp),"--batch","--no-tty","--pinentry-mode","loopback",
        "--passphrase-fd","0","--output",str(archive),"--decrypt",str(sealed)],
        input=(secret+"\n").encode(),stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,check=True,timeout=50)
    dest=tmp/"verified"
    dest.mkdir(mode=0o700)
    with tarfile.open(archive,"r:gz") as tar:
        members=tar.getmembers()
        assert len({m.name for m in members})==len(members)
        assert len(members)<100 and sum(m.size for m in members)<100_000_000
        for m in members:
            path=PurePosixPath(m.name)
            assert m.isfile() and not path.is_absolute() and ".." not in path.parts
            out=dest/path
            out.parent.mkdir(parents=True,exist_ok=True)
            with out.open("xb") as f:
                f.write(tar.extractfile(m).read())
    manifest=read(dest/"archive-manifest.json")
    measured={p.relative_to(dest).as_posix():sha256(p.read_bytes()).hexdigest()
              for p in dest.rglob("*") if p.is_file() and p.name!="archive-manifest.json"}
    assert measured==manifest["sha256"]
    assert manifest["complete_arms"]==n and manifest["planned_arms"]==4 and len(manifest["missing"])==4-n
    plan=read(dest/"plan.json")
    assert plan["plan_id"]==PLAN and plan["arms"]==["native_cdea","native_cdea_asrs"]
    return dest, len(measured)


def unpack_journal(folder):
    rows=[json.loads(line) for line in (folder/"model.jsonl").read_text().splitlines()]
    for i,r in enumerate(rows,1):
        assert r["round"]==i
        if "prompt" in r:
            assert r["prompt_sha256"]==sha256(r["prompt"].encode()).hexdigest()
    return rows


def recreate(out, folder, rows):
    first=[r for r in rows if r["status"]=="received"]
    assert rows[:len(first)]==first and len(rows)==len(first)+1
    failed=rows[-1]
    confirmed=[]
    shapes=[]
    decisions=[]
    import asrs_stop
    transition=asrs_stop.choose
    from unittest.mock import patch

    def gate(g,**flags):
        selected=transition(g,**flags)
        cert=g.get("bounded_certificate") or {}
        cond=g.get("conditions",{}).get(g.get("proposed"),{})
        decisions.append(dict(stage=selected.action.value,qualifies=safe(g.get("qualification")),
             status=safe(g.get("terminal_status")),typed_conditions=cond,
             bounded_domain=safe(cert.get("domain")),global_exclusion=safe(cert.get("global_exclusion")),
             certificate_refs=cert.get("coverage_refs"),unresolved_material=len(g.get("material_rivals",[]))))
        return selected

    def wire(req):
        payload=json.loads(req.content)
        err=None
        try:
            allow(payload,"native_cdea_asrs")
        except Denied as e:
            err=str(e)
        canonical=normalize(payload,"native_cdea_asrs")
        allow(canonical,"native_cdea_asrs")
        assert canonical["max_tokens"]==16384 and "max_completion_tokens" not in canonical
        assert canonical["messages"]==payload["messages"] and canonical["response_format"]==payload["response_format"]
        messages=payload.get("messages")
        body=messages[0]["content"] if isinstance(messages,list) and len(messages)==1 else None
        header=req.headers.get("x-stainless-retry-count")
        digest=sha256(body.encode()).hexdigest() if isinstance(body,str) else None
        assert digest is not None and digest==failed.get("prompt_sha256")
        shapes.append(dict(keys=sorted(payload),max_tokens=payload.get("max_tokens"),
             max_completion_tokens=payload.get("max_completion_tokens"),temperature=payload.get("temperature"),
             roles=[safe(m.get("role")) for m in messages] if isinstance(messages,list) else None,
             response_format_type=safe((payload.get("response_format") or {}).get("type")),
             retry_header=header,guard_denied=err is not None,denial=err,
             archive_prompt_hash_match=True,repaired_mock_guard_allows=True,
             canonical_provider_output_max=canonical["max_tokens"]))
        return httpx.Response(429,json={"error":{"message":"Offline replay stops at the archived failed call"}})

    with OpenAI(base_url="https://archive-replay.invalid/v1",api_key="never-a-provider-key",max_retries=0,
                http_client=httpx.Client(transport=httpx.MockTransport(wire))) as mocked:
        def model(**kw):
            i=len(confirmed)
            if i<len(first):
                r=first[i]
                assert kw["max_tokens"]==4096 and kw["messages"][0]["content"]==r["prompt"]
                confirmed.append(i)
                return NS(id=r["response_id"],model=r["model"],usage=NS(model_dump=lambda **_:r["usage"]),
                    choices=[NS(finish_reason=r["finish_reason"],message=NS(content=r["text"]))])
            return mocked.chat.completions.create(**kw)
        sdk=NS(chat=NS(completions=NS(create=model)))
        with (out.parent/"last.private").open("a") as private,redirect_stdout(private),patch.object(asrs_stop,"choose",gate):
            execute(ROOT,CASE,out,cdea=True,asrs=True,settings=SETTINGS,model="qwen3.8-flash",temperature=0.0,qwen=False,
                    sdk=sdk,stateful_cdea=True,shared_output_protocol=True,best_effort=True,adaptive_review=True,
                    joint_review=True,bounded_code_review=True,selective_review=True)
    assert len(confirmed)==len(first) and len(shapes)==1
    print("R2_INTERRUPTED_WIRE "+json.dumps(dict(case=CASE,arm=ARM,fixed_received_diagnostic_replies=len(first),
         replayed_actual_review_request=shapes[0],frozen_gate=decisions,
         exact_same_pre_review_receipts=(read(folder/"ledger.json")==read(out/"ledger.json")),
         provider_calls=0,actual_response_replayed=False)),flush=True)


def main(folder):
    install_denials(ROOT)
    with TemporaryDirectory() as tmp:
        d=Path(tmp)
        secret=os.environ.pop("RCA_TRACE_ARCHIVE_PASSPHRASE")
        complete, n_completed=unpack(folder/"replay-complete.gpg",d/"complete",secret,COMPLETE,3)
        interrupted, n_interrupted=unpack(folder/"replay-interrupted.gpg",d/"interrupted",secret,INTERRUPTED,1)
        path=interrupted/CASE/ARM
        assert not (complete/CASE/ARM).exists()
        events=read(path/"reviews.json")
        rows=unpack_journal(path)
        safe_events=[dict(phase=safe(e.get("review_phase")),outcome=safe(e.get("decision")),
                reason=safe((e.get("asrs_decision") or {}).get("reason")),
                verdict=safe(e.get("verdict")),attempts=len(e.get("review_attempts",[])),
                failure=e.get("review_execution_failure")) for e in events]
        print("R2_INTERRUPTED_HASH "+json.dumps(dict(case=CASE,arm=ARM,complete_arm_hash_count=n_completed,
             interrupted_arm_hash_count=n_interrupted,rows=len(rows),received=sum(r["status"]=="received" for r in rows),
             last_status=safe(rows[-1]["status"]),last_provider_status=rows[-1].get("provider_status"),
             qualified_terminal_events=safe_events,provider_calls=0)),flush=True)
        recreate(d/"replay",path,rows)


if __name__=="__main__":
    try:
        main(Path(sys.argv[1]))
    except Exception as exc:
        import traceback
        where=[(Path(f.filename).name,f.lineno) for f in traceback.extract_tb(exc.__traceback__)]
        sys.exit("R2_FORENSIC_ERROR "+type(exc).__name__+" "+str(where))
