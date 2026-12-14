"""Exactly one frozen CDEA request per variant; no agent action execution."""
import base64
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
from types import SimpleNamespace

PAIR = "c39394f2feae70712a68516dc5b8ea1b706d2d2b916e88c13faba093e78731a5"
HASHES = {
    "without_recovery": "3239333ae06cdf39d5b7f327d5a8686022ba0318ff0ce04434851e8b197933be",
    "with_recovery": "2b862bd3294141f44ada92c3aa08160db9a7eacf0cc197a39af3c8f2ed228720",
}
PREFIX = "8180928c533cd02923ad10b9f07bdb259b1ff221734dc3b31fc89d2f440e338b"
RUN_BASE = "3aa0799729ace4224d4eb5909f301282a9a976b7"
CAP, RESERVE = 2770048, 1385024
REPO = "Tdypositive/Cloud-OpsBench"
BRANCH = "research/rca-evidence-validation-2026-12-14"
LEDGER = ".github/rca-pilot-ledger/performance24-request9-c39394f2-once.json"
ENDPOINT = "https://dashscope.aliyuncs.com/compatible-mode/v1"
AUTH = "Sentinel_f341fe363ef48191a25455343246995a"


def digest(value):
    return hashlib.sha256(json.dumps(value,sort_keys=True,separators=(",",":")).encode()).hexdigest()


def prepare(source, secret):
    from overnight_pair_readback import audit, SEALED, PLAN, FROZEN, read, verify_live_format_recovery
    with TemporaryDirectory() as directory:
        tmp = Path(directory)
        audit.SEALED_SHA = SEALED
        root = audit.unpack(source,tmp,secret)
        plan = read(root/"plan.json")
        assert plan["plan_id"] == PLAN and plan["code_revision"] == FROZEN
        frozen, packets = verify_live_format_recovery(root,tmp,plan)
    assert digest(frozen) == PAIR and frozen["common_prefix_sha256"] == PREFIX
    assert set(packets) == set(HASHES)
    assert {tag:digest(payload) for tag,payload in packets.items()} == HASHES
    for payload in packets.values():
        assert set(payload) <= {"model","messages","temperature","max_tokens","response_format","extra_body"}
        assert (payload["model"],payload["temperature"],payload["max_tokens"]) == ("qwen3.8-flash",0,4096)
        assert len(payload["messages"]) == 1 and payload["messages"][0]["role"] == "user"
    return packets


def known_charge(usage):
    assert isinstance(usage,dict)
    inp,out,total = (usage.get(k) for k in ("prompt_tokens","completion_tokens","total_tokens"))
    assert all(type(x) is int and x>=0 for x in (inp,out,total))
    assert total == inp+out and total > 0
    details = usage.get("completion_tokens_details") or {}
    reason = details.get("reasoning_tokens")
    reason = 0 if reason is None else reason
    assert type(reason) is int and 0<=reason<=262144
    assert inp<=991808 and out<=131072 and total+reason<=RESERVE
    return {"input":inp,"output":out,"reasoning":reason,"actual":total,"charge":total+reason}


def run_pair(packets, identity, write, send, assess, emit_result):
    assert set(packets) == set(HASHES) and CAP == RESERVE*2
    journal = {"identity":identity,"rows":[]}
    sha = write(journal,None)
    outcomes = {}
    status = "complete"
    for arm in HASHES:
        assert all(r["state"]=="settled" for r in journal["rows"])
        assert sum(r["charge"] for r in journal["rows"])+RESERVE <= CAP
        row = {"arm":arm,"state":"reserved","charge":RESERVE}
        journal["rows"].append(row)
        sha = write(journal,sha)
        try:
            response = send(arm,packets[arm])
            used = known_charge(response.get("usage"))
        except Exception:
            status = "response_or_usage_unconfirmed_stop"
            break
        row.update(used,state="settled")
        try:
            sha = write(journal,sha)
        except Exception:
            status = "settlement_write_unconfirmed_stop"
            break
        try:
            outcomes[arm] = assess(response)
        except Exception:
            outcomes[arm] = {"classification":"response_could_not_be_classified"}
    emit_result({"identity":identity,"status":status,"outcomes":outcomes,
                 "provider_usage_known":sum(r.get("actual",0) for r in journal["rows"] if r["state"]=="settled"),
                 "durable_accounting_may_be_more_conservative":status=="settlement_write_unconfirmed_stop",
                 "journal_rows":journal["rows"],"executed_actions":0,"submissions":0,"retries":0})
    return status


def self_test():
    from copy import deepcopy
    for scenario,count in (("happy",2),("transport",1),("bad_usage",1),("settle_fail",1)):
        saved=[]; calls=[]; results=[]
        def write(journal,sha):
            assert sha == (None if not saved else str(len(saved)))
            if scenario=="settle_fail" and saved and journal["rows"][-1]["state"]=="settled":
                raise OSError()
            saved.append(deepcopy(journal))
            return str(len(saved))
        def send(arm,payload):
            assert saved[-1]["rows"][-1]=={"arm":arm,"state":"reserved","charge":RESERVE}
            calls.append(arm)
            if scenario=="transport":
                raise OSError()
            return {"usage":{"prompt_tokens":10,"completion_tokens":9,"total_tokens":19 if scenario!="bad_usage" else 0}}
        run_pair(dict.fromkeys(HASHES,{}),{},write,send,lambda _:{"classification":"mock"},results.append)
        assert len(calls)==count and len(set(calls))==count
        assert len(results)==1 and results[0]["executed_actions"]==results[0]["submissions"]==results[0]["retries"]==0
        assert sum(r["charge"] for r in saved[-1]["rows"])<=CAP
        if scenario!="happy":
            assert saved[-1]["rows"][-1]["state"]=="reserved"
    print("FORMAT_PAIR_GUARD "+json.dumps({"pair_id":PAIR,"cap":CAP,"reservation":RESERVE,
        "mock_scenarios":4,"provider_requests":0,"no_actions_no_submit_no_retries":True}),flush=True)


def live(packets, archive_secret, out):
    import httpx
    from openai import OpenAI
    from native_baseline import native_module
    from native_main_experiment import ROOT
    from semantic_sidecar_parser import SemanticSidecarParser

    assert os.environ["GITHUB_REPOSITORY"] == REPO and os.environ["GITHUB_REF"] == "refs/heads/"+BRANCH
    assert os.environ["GITHUB_RUN_ATTEMPT"] == "1" and os.environ["GITHUB_EVENT_NAME"] == "push"
    event = json.loads(Path(os.environ["GITHUB_EVENT_PATH"]).read_bytes())
    assert event["before"] == RUN_BASE and event["forced"] is False
    run = os.environ["GITHUB_RUN_ID"]
    assert run.isdigit()
    git,key = [os.environ.pop(n,"") for n in ("PAIR_GITHUB","PAIR_PROVIDER")]
    assert len({git,key,archive_secret})==3 and all(len(x.strip())>=16 and "\n" not in x and "\r" not in x for x in (git,key,archive_secret))
    out.mkdir(mode=0o700,exist_ok=False)
    identity = {"pair_id":PAIR,"run":run,"owner_message":AUTH,"cap":CAP,"hashes":HASHES,
                "case":"boutique/performance/24","request_number":9}
    uri = f"https://api.github.com/repos/{REPO}/contents/{LEDGER}"
    headers = {"Authorization":"Bearer "+git,"Accept":"application/vnd.github+json"}
    parser = SemanticSidecarParser(native_module(ROOT).OutputParser())
    tool_names={"GetAlerts","GetErrorLogs","DescribeResource","GetResources","GetAppYAML","ListCodeFiles",
        "GetSourceCode","GetClusterConfiguration","GetServiceDependencies","CheckServiceConnectivity",
        "CheckNodeServiceStatus","SelectSymptom"}
    with (httpx.Client(headers=headers,follow_redirects=False,trust_env=False,timeout=20,
                       transport=httpx.HTTPTransport(retries=0)) as hub,
          httpx.Client(follow_redirects=False,trust_env=False,timeout=180,
                       transport=httpx.HTTPTransport(retries=0)) as cloud):
        assert hub.get(uri,params={"ref":BRANCH}).status_code == 404
        provider=OpenAI(api_key=key,base_url=ENDPOINT,max_retries=0,timeout=180,http_client=cloud)
        def write(journal,old_sha):
            body=base64.b64encode(json.dumps(journal,sort_keys=True).encode()).decode()
            args={"message":"Reserve or settle frozen format pair once","branch":BRANCH,"content":body}
            if old_sha is not None:
                args["sha"]=old_sha
            reply=hub.put(uri,json=args)
            assert reply.status_code==(201 if old_sha is None else 200)
            readback=hub.get(uri,params={"ref":BRANCH})
            assert readback.status_code==200
            live_file=readback.json()
            assert live_file["sha"]==reply.json()["content"]["sha"]
            assert json.loads(base64.b64decode(live_file["content"]))==journal
            return live_file["sha"]

        raw_files=[]
        def send(arm,payload):
            assert digest(payload)==HASHES[arm]
            response=provider.chat.completions.create(**payload)
            row=response.model_dump(mode="json")
            raw_files.append((arm,row))
            return row

        def assess(row):
            choice, = row["choices"]
            if choice.get("finish_reason")!="stop":
                return {"classification":"unfinished"}
            raw=choice["message"].get("content")
            parsed=parser.parse(raw) if isinstance(raw,str) else {}
            if not isinstance(parsed,dict) or parsed.get("type")!="tool":
                return {"classification":"invalid_or_unparsed"}
            name=parsed.get("action_name")
            args=parsed.get("action_input")
            if name=="Submit":
                return {"classification":"submit_proposed_not_executed","valid_payload":not parser.validate_submit_payload(args)}
            if name not in tool_names or not isinstance(args,dict):
                return {"classification":"unknown_or_invalid_action_not_executed"}
            levels={"node","nodes","pod","pods","service","services","deployment","deployments","replicaset","replicasets"}
            level=args.get("resource_type")
            # Emit no model text, target names, commands or arguments.
            return {"classification":"tool_proposed_not_executed","tool":name,
                    "resource_class":level if isinstance(level,str) and level in levels else None,
                    "has_explicit_target":any(bool(args.get(k)) for k in ("name","app_name","pod_name","node_name","service_name"))}

        def publish(report):
            (out/"summary.json").write_text(json.dumps(report,sort_keys=True)+"\n")
            print("FORMAT_PAIR_RESULT "+json.dumps(report,sort_keys=True),flush=True)

        status=run_pair(packets,identity,write,send,assess,publish)
    if raw_files:
        with TemporaryDirectory() as temp:
            raw=json.dumps(dict(raw_files),sort_keys=True).encode()
            source=Path(temp)/"response.json"
            source.write_bytes(raw)
            subprocess.run(["gpg","--homedir",temp,"--batch","--yes","--no-tty","--pinentry-mode","loopback",
                "--passphrase-fd","0","--cipher-algo","AES256","--output",str(out/"responses.gpg"),
                "--symmetric",str(source)],input=(archive_secret+"\n").encode(),
                stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,check=True,timeout=45)
    return status


def main():
    mode=sys.argv[1]
    if mode=="self-test":
        return self_test()
    assert mode in {"verify","live"}
    secret=os.environ.pop("RCA_TRACE_ARCHIVE_PASSPHRASE")
    if mode=="verify":
        assert not any(os.environ.get(k) for k in ("PAIR_PROVIDER","RCA_API_KEY","OPENAI_API_KEY","DASHSCOPE_API_KEY"))
    packets=prepare(Path(sys.argv[2]),secret)
    if mode=="verify":
        print("FORMAT_PAIR_PACKETS "+json.dumps({"pair_id":PAIR,"payloads":HASHES,"provider_requests":0}),flush=True)
    elif live(packets,secret,Path(sys.argv[3]))!="complete":
        sys.exit(2)


if __name__=="__main__":
    try:
        main()
    except Exception as exc:
        import traceback
        frames=[(Path(row.filename).name,row.lineno) for row in traceback.extract_tb(exc.__traceback__)]
        sys.exit("FORMAT_PAIR_ABORT "+json.dumps({"type":type(exc).__name__,"frames":frames}))
