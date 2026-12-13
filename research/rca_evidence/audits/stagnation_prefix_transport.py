"""Exact one-use transport for the separately authorized synthesis prefix pair."""
import base64
from copy import deepcopy
from hashlib import sha256
import json
import os
from pathlib import Path
import re
import secrets
import subprocess
import sys
from tempfile import TemporaryDirectory

import httpx
from native_baseline import native_module
from native_main_experiment import ROOT, digest, research_source_fingerprint
import route_cdea_live_guard as guard
import route_paid_readback as archive
from stagnation_prefix_preflight import (ARMS, CAP, CASE, ENDPOINT, PIN, TURN)
from stagnation_prefix_preflight import PLAN_ID, REVISION, RUBRIC, SEALED_SHA, reconstruct

TRIAL = "503477f86440cd2d3c413780373fe3a3f8368390ad9b92e93b6d7a977008406f"
WORKFLOW = ".github/workflows/rca-cdea-synthesis-prefix-authorized.yml"
REPO, BRANCH = guard.REPO, guard.BRANCH
REF = "refs/heads/" + BRANCH
URI = f"https://api.github.com/repos/{REPO}/contents/.github/rca-pilot-ledger/{TRIAL}.json"


def live_event(env, event):
    required = dict(GITHUB_REPOSITORY=REPO, GITHUB_REF=REF,
                    GITHUB_RUN_ATTEMPT="1", GITHUB_EVENT_NAME="push")
    head, before, run = (env.get(k,"") for k in ("GITHUB_SHA","SYNTHESIS_ALLOW_BEFORE","GITHUB_RUN_ID"))
    if (any(env.get(k)!=v for k,v in required.items()) or not run.isdigit()
            or not all(re.fullmatch(r"[0-9a-f]{40}", x) for x in (head,before))
            or env.get("GITHUB_WORKFLOW_REF") != f"{REPO}/{WORKFLOW}@{REF}"
            or event.get("before")!=before or event.get("after")!=head or event.get("ref")!=REF
            or any(event.get(k) is not False for k in ("forced","deleted","created"))):
        raise guard.Denied("Not the one authorized push")
    return head,run


def validated(path):
    plan = archive.read(path)
    fields = {k:v for k,v in plan.items() if k!="trial_id"}
    assert digest(fields) == plan["trial_id"] == TRIAL
    assert (plan["revision"],plan["archived_revision"],plan["archived_plan_id"],plan["sealed_sha256"]
            ) == (PIN,REVISION,PLAN_ID,SEALED_SHA)
    assert plan["case"]==CASE and plan["frozen_turn"]==TURN and list(plan["arms"])==list(ARMS)
    assert plan["endpoint"] == ENDPOINT and plan["timeout_seconds"] == 180
    assert plan["reservation_per_request"]==guard.RESERVE and plan["conservative_total_cap"]==CAP==2_770_048
    assert plan["automatic_retries"]==0 and plan["max_live_provider_requests"]==2
    assert plan["asrs"] is False and plan["execute_returned_actions"] is False and plan["complete_live_diagnoses"]==0
    assert plan["rubric"]==RUBRIC
    return plan


def payloads(scratch, manifest, sealed, secret):
    archive.SEALED_SHA=SEALED_SHA
    folder=archive.unpack(sealed,scratch,secret)
    packets,prefix,inputs,native=reconstruct(scratch,folder/CASE/"native_cdea",archive.read(folder/"plan.json"))
    assert manifest["fixed_replies_before"]==prefix and manifest["inputs_sha256"]==digest(inputs)
    assert manifest["native_code_sha256"]==digest(native)
    assert manifest["research_runtime_sha256"]==digest(research_source_fingerprint())
    for arm in ARMS:
        guard.allow(packets[arm])
        assert digest(packets[arm])==manifest["request_sha256"][arm]
    return packets


def client(token, timeout, accept):
    return httpx.Client(headers={"Authorization":"Bearer "+token,"Accept":accept},
                        timeout=timeout, follow_redirects=False, trust_env=False,
                        transport=httpx.HTTPTransport(retries=0))


class DurableCAS:
    def __init__(self, hub):
        self.hub=hub

    def read(self):
        rv=self.hub.get(URI,params={"ref":BRANCH})
        if rv.status_code == 404:
            return 0,None
        if rv.status_code != 200:
            raise guard.Denied("Ledger unavailable")
        obj=rv.json()
        if obj.get("encoding")!="base64" or not re.fullmatch(r"[0-9a-f]{40}",obj.get("sha","")):
            raise guard.Denied("Invalid ledger readback")
        return obj["sha"],json.loads(base64.b64decode(obj["content"]))

    def save(self, expected, value):
        update=dict(branch=BRANCH,message="Record one-use synthesis probe reservation",
                    content=base64.b64encode(json.dumps(value,sort_keys=True).encode()).decode())
        if expected:
            update["sha"]=expected
        result=self.hub.put(URI,json=update)
        if result.status_code!=(200 if expected else 201):
            raise guard.Denied("Unconfirmed ledger write; do not retry")
        sha,row=self.read()
        if sha != result.json()["content"]["sha"] or row != value:
            raise guard.Denied("Ledger readback mismatch; do not retry")


def perform(store, manifest, packets, dispatch, publish, *, identity):
    """All calls are serialized; an unresolved request must block arm two."""
    assert set(packets)==set(ARMS)
    for arm in ARMS:
        guard.allow(packets[arm])
        if manifest["request_sha256"][arm]!=digest(packets[arm]):
            raise guard.Denied("Unexpected request payload")
    if store.read()!=(0,None):
        raise guard.Denied("Probe already claimed")
    journal=dict(identity=identity,rows=[])
    store.save(0,journal)
    for arm in ARMS:
        version,current=store.read()
        if (current!=journal or any(r["status"]!="settled" for r in journal["rows"])
                or sum(r["charge"] for r in journal["rows"])+guard.RESERVE>CAP):
            raise guard.Denied("Unsettled request, concurrent change, or exhausted cap")
        row=dict(arm=arm,status="reserved",charge=guard.RESERVE)
        journal["rows"].append(row)
        store.save(version,journal)
        publish("reserved",journal)
        obj,proof=dispatch(arm,packets[arm])
        charge=guard.usage_charge(obj)
        usage=obj["usage"]
        rows=deepcopy(journal["rows"])
        version,checked=store.read()
        if checked!=journal:
            raise guard.Denied("Reservation changed")
        rows[-1].update(status="settled",charge=charge,prompt_tokens=usage["prompt_tokens"],
                        completion_tokens=usage["completion_tokens"],provider_total_tokens=usage["total_tokens"],
                        reasoning_tokens=usage["completion_tokens_details"]["reasoning_tokens"],**proof)
        journal["rows"]=rows
        store.save(version,journal)
        publish("settled",journal)


def fixtures(manifest, packets):
    def deny(f):
        try:
            f()
        except guard.Denied:
            return
        raise AssertionError("Expected a dispatch denial")
    effects=[]
    def send(arm,p):
        effects.append(arm)
        return dict(model="qwen3.8-flash",usage=dict(prompt_tokens=guard.IN_MAX,
            completion_tokens=guard.OUT_MAX,total_tokens=guard.IN_MAX+guard.OUT_MAX,
            completion_tokens_details=dict(reasoning_tokens=guard.THOUGHT_MAX))),{}
    def run(store, req=packets, send=send):
        return perform(store,manifest,req,send,lambda *_:None,identity="fixture")
    good=guard.FixtureCAS()
    run(good)
    assert effects==list(ARMS) and sum(r["charge"] for r in good.read()[1]["rows"])==CAP
    deny(lambda:run(good))
    invalid=deepcopy(packets)
    invalid["control"]["messages"][0]["content"]+="altered"
    deny(lambda:run(guard.FixtureCAS(),invalid))
    assert effects==list(ARMS)
    def bad(arm,p):
        effects.append(arm)
        return {},{}
    lost=guard.FixtureCAS()
    deny(lambda:run(lost,send=bad))
    assert effects==[*ARMS,ARMS[0]]
    assert lost.read()[1]["rows"]==[dict(arm=ARMS[0],status="reserved",charge=guard.RESERVE)]
    deny(lambda:run(lost))
    assert len(effects)==3


def seal(scratch, secret, value, path):
    plain=scratch/"plaintext"
    plain.write_bytes(value)
    cmd=["gpg","--homedir",str(scratch),"--batch","--no-tty","--pinentry-mode","loopback","--passphrase-fd","0"]
    def gpg(args):
        return subprocess.run(cmd+args,input=(secret+"\n").encode(),capture_output=True,check=True,timeout=55).stdout
    try:
        gpg(["--symmetric","--cipher-algo","AES256","--output",str(path),str(plain)])
        assert gpg(["--decrypt",str(path)])==value
    finally:
        plain.unlink()
    return sha256(path.read_bytes()).hexdigest()


def classify(obj,parser):
    choices=obj.get("choices")
    if not isinstance(choices,list) or len(choices)!=1:
        return dict(parseable=False,native_submit_shape_valid=None,finish="unexpected")
    choice=choices[0]
    text=(choice.get("message") or {}).get("content")
    p=parser.parse(text) if isinstance(text,str) else {}
    finish=choice.get("finish_reason")
    valid=p.get("type")=="tool" and finish=="stop"
    known={"Submit","SelectSymptom","GetAlerts","GetResources","DescribeResource","GetClusterConfiguration",
           "GetAppYAML","GetErrorLogs","GetServiceDependencies","CheckNodeServiceStatus",
           "CheckServiceConnectivity","ListCodeFiles","GetSourceCode"}
    action=p.get("action_name")
    return dict(parseable=valid,proposed_action=(action if action in known else "other") if valid else None,
        native_submit_shape_valid=(
        parser.validate_submit_payload(p["action_input"]) is None if valid and p["action_name"]=="Submit" else None),
        finish=finish if finish in {"stop","length","content_filter"} else "other")


def main():
    mode,plan,archive_path,out=sys.argv[1:]
    manifest=validated(Path(plan))
    secret=os.environ.pop("SYNTHESIS_ARCHIVE","")
    assert len(secret)>=16 and not {"\n","\r"}.intersection(secret)
    out=Path(out)
    out.mkdir(parents=True,exist_ok=True)
    with TemporaryDirectory() as temp:
        scratch=Path(temp)
        packets=payloads(scratch,manifest,Path(archive_path),secret)
        fixtures(manifest,packets)  # before live client creation, always
        seal(scratch,secret,b"synthesis-transport-preflight",scratch/"fixture.gpg")
        print("SYNTHESIS_GUARD "+json.dumps(dict(trial_id=TRIAL,cap=CAP,fixture_passed=True,provider_calls=0)),flush=True)
        if mode=="offline":
            return
        assert mode=="live"
        head,run=live_event(os.environ,archive.read(Path(os.environ["GITHUB_EVENT_PATH"])))
        key,token=(os.environ.pop(k,"") for k in ("SYNTHESIS_PROVIDER","SYNTHESIS_GIT"))
        assert len({key,token,secret})==3 and all(len(s.strip())>=16 and "\r" not in s and "\n" not in s for s in (key,token))
        parser=native_module(ROOT).OutputParser()
        ids=dict(zip(ARMS,secrets.SystemRandom().sample(["blind_17","blind_80"],len(ARMS)),strict=True))
        seal(scratch,secret,json.dumps(ids,sort_keys=True).encode(),out/"unmask-separately.gpg")
        seal(scratch,secret,json.dumps(dict(rubric=RUBRIC,common_context=packets["control"]["messages"][0]["content"]),
             sort_keys=True).encode(),out/"blind-review-context.gpg")

        def transport(arm,p):
            with client(key,180,"application/json") as cloud:
                rv=cloud.post(ENDPOINT,json=p)
            reply_id=ids[arm]
            if rv.status_code!=200:
                seal(scratch,secret,rv.content,scratch/"private-http-failure.gpg")
                raise guard.Denied("Provider did not confirm successful response")
            obj=rv.json()
            matches=obj.get("choices")
            if not isinstance(matches,list) or len(matches)!=1:
                raise guard.Denied("Unexpected completion count")
            choice=matches[0]
            blind=dict(content=(choice.get("message") or {}).get("content"),
                       finish_reason=choice.get("finish_reason"))
            sealed=out/f"{reply_id}.gpg"
            seal(scratch,secret,json.dumps(blind,sort_keys=True).encode(),sealed)
            os.utime(sealed,(1735689600,1735689600))
            return obj,dict(blind_reply_sealed=True,parser=classify(obj,parser))

        def publish(phase,journal):
            # Do not publish the blind-id mapping in the ledger or logs.
            report=dict(trial_id=TRIAL,cap=CAP,phase=phase,rows=journal["rows"],
                        provider_requests_reserved=len(journal["rows"]),
                        provider_requests_settled=sum(r["status"]=="settled" for r in journal["rows"]),
                        projected_live_diagnoses=0,executed_returned_actions=0,official_scoring=False,
                        blinded_semantic_review="pending_sealed_review")
            (out/"verified-summary.json").write_text(json.dumps(report,sort_keys=True)+"\n")
            print("SYNTHESIS_LIVE "+json.dumps(report,sort_keys=True),flush=True)

        with client(token,15,"application/vnd.github+json") as hub:
            rv=hub.get(f"https://api.github.com/repos/{REPO}/git/ref/heads/{BRANCH}")
            if rv.status_code!=200 or rv.json()["object"]["sha"]!=head:
                raise guard.Denied("Launcher branch head changed before claim")
            perform(DurableCAS(hub),manifest,packets,transport,publish,
                    identity=dict(trial=TRIAL,head=head,run=run,attempt=1))


if __name__=="__main__":
    try:
        main()
    except Exception as exc:
        import traceback
        where=[(Path(f.filename).name,f.lineno) for f in traceback.extract_tb(exc.__traceback__)]
        sys.exit("SYNTHESIS_GUARD_ERROR "+json.dumps(dict(kind=type(exc).__name__,where=where)))
