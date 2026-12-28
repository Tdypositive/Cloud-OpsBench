"""Dormant execution guard for the exact paired CDEA refreeze.

No provider client, token, endpoint routing, or paid entry point is present.
A subsequent authorized launcher must bind the store to durable cross-run CAS
and supply an independently verified single-attempt provider transport.
"""
import base64
from contextlib import contextmanager
from copy import deepcopy
from hashlib import sha256
from http.server import BaseHTTPRequestHandler, HTTPServer
import json
import secrets
from threading import Lock, Thread

OLD_PLAN = "9286efdcd142576a6bf3a36b6b661e7d76c74d42ab52aadd08b6f722aabc94d8"
REPO = "Tdypositive/Cloud-OpsBench"
BRANCH = "research/rca-cdea-evidence-handles"
FROZEN = "4460b23b2bdb35be3bf81e23d3dc607970412f7d"
PLAN = "d492a5740b4c6dad9678381add1b3f0944f17aa4bd86864e295008707ca08779"
PROJECTION = "d26351e6e63f880171febf40a4a249f05a8764ea7aeea9ef692a577379be8ed6"
# Unchanged conservative context/output/thought maxima from guard 49089777037.
# Reasoning is separately charged even if provider totals already include it.
IN_MAX, OUT_MAX, THOUGHT_MAX = 991_808, 131_072, 262_144
RESERVE = IN_MAX + OUT_MAX + THOUGHT_MAX


class Denied(RuntimeError):
    pass


def digest(obj):
    return sha256(json.dumps(obj,sort_keys=True,separators=(",",":"),ensure_ascii=False).encode()).hexdigest()


def freeze_identity(plan):
    fields={k:v for k,v in plan.items() if k!="plan_id"}
    projection={k:v for k,v in fields.items() if k not in ("code_revision","research_source_fingerprint")}
    if (plan.get("plan_id")!=PLAN or plan.get("code_revision")!=FROZEN
            or digest(fields)!=PLAN or digest(projection)!=PROJECTION):
        raise Denied("Frozen assignments, settings, or source mismatch")
    return tuple((row["case"],arm) for row in plan["assignments"] for arm in row["arms"])


def allow(p):
    if not isinstance(p,dict) or set(p)-{"model","messages","temperature","max_tokens",
                                        "response_format","stream","n"}:
        raise Denied("Unrecognized request shape")
    msgs=p.get("messages")
    if (p.get("model")!="qwen3.8-flash" or type(p.get("temperature")) not in (int,float)
            or p["temperature"]!=0.0 or type(p.get("max_tokens")) is not int or p["max_tokens"]!=4096
            or p.get("stream",False) is not False or type(p.get("n",1)) is not int or p.get("n",1)!=1
            or not isinstance(msgs,list) or len(msgs)!=1 or not isinstance(msgs[0],dict)
            or set(msgs[0])!={"role","content"} or msgs[0]["role"]!="user"
            or not isinstance(msgs[0]["content"],str)
            or p.get("response_format") not in (None,{"type":"json_object"})):
        raise Denied("Request differs from frozen diagnostic route")


def usage_charge(content):
    u=content.get("usage")
    if not isinstance(u,dict):
        raise Denied("Missing usage; full reservation retained")
    d=u.get("completion_tokens_details")
    p,c,t,r=(u.get("prompt_tokens"),u.get("completion_tokens"),u.get("total_tokens"),
             d.get("reasoning_tokens") if isinstance(d,dict) else None)
    if (any(type(x) is not int or x<0 for x in (p,c,t,r)) or not 0<t==p+c
            or p>IN_MAX or c>OUT_MAX or r>THOUGHT_MAX or content.get("model")!="qwen3.8-flash"):
        raise Denied("Incomplete or unexpected usage/response; full reservation retained")
    return t+r


class GitHubCAS:
    """Dormant Contents CAS adapter from guard 49089777037.

    Requires an injected GitHub-only client, with HTTP retries and redirects
    disabled. No credentials, client construction or live CLI exists here.
    """
    def __init__(self,client):
        self.client=client
        self.url=f"https://api.github.com/repos/{REPO}/contents/.github/rca-pilot-ledger/{PLAN}.json"

    def read(self):
        r=self.client.get(self.url,params={"ref":BRANCH})
        if r.status_code==404:
            return 0,None
        if r.status_code!=200:
            raise Denied("Ledger read unavailable")
        blob=r.json()
        if (blob.get("encoding")!="base64" or not isinstance(blob.get("sha"),str)
                or len(blob["sha"])!=40):
            raise Denied("Unexpected ledger payload")
        return blob["sha"],json.loads(base64.b64decode(blob["content"]))

    def save(self,expected,value):
        payload=dict(branch=BRANCH,message="Record scoped paired CDEA execution ledger",
                     content=base64.b64encode(json.dumps(value,sort_keys=True).encode()).decode())
        if expected!=0:
            payload["sha"]=expected
        r=self.client.put(self.url,json=payload)
        if r.status_code!=(201 if expected==0 else 200):
            raise Denied("Ledger compare-and-swap unconfirmed; no retry")


def quarantine_incomplete(arm_path,incomplete_root,index):
    """Preserve an interrupted native trace outside the official scorer tree."""
    incomplete_root.mkdir(parents=True,exist_ok=True,mode=0o700)
    target=incomplete_root/("arm-%02d"%index)
    if target.exists() or not arm_path.is_dir():
        raise Denied("Incomplete arm quarantine conflict")
    return arm_path.rename(target)


class FixtureCAS:
    """Synthetic implementation of create-only/CAS; never use for a paid launch."""
    def __init__(self):
        self.value=None
        self.version=0
        self.lock=Lock()

    def read(self):
        with self.lock:
            return self.version,deepcopy(self.value)

    def save(self,expected,value):
        with self.lock:
            if expected!=self.version or (expected==0)!=(self.value is None):
                raise Denied("Ledger compare-and-swap unconfirmed; no retry")
            self.value=deepcopy(value)
            self.version+=1


class Ledger:
    def __init__(self,store,plan,*,limit,run,attempt):
        self.order=freeze_identity(plan)
        if type(limit) is not int or limit<=0 or type(attempt) is not int or attempt!=1 or not run:
            raise Denied("Invalid execution cap, run identity, or retry attempt")
        self.store=store
        self.identity=dict(plan=PLAN,limit=limit,run=run,attempt=attempt)

    def claim(self):
        # Prior launch blocks every retry, including a conflicting/new run ID.
        self.store.save(0,dict(identity=self.identity,arms=[],rows=[]))

    def read(self):
        version,s=self.store.read()
        if not s or s.get("identity")!=self.identity:
            raise Denied("Absent or mismatched execution claim")
        arms,rows=s["arms"],s["rows"]
        if ([tuple(a["pair"]) for a in arms]!=list(self.order[:len(arms)])
                or any(a["state"]!="complete" for a in arms[:-1])
                or any(type(r["arm"]) is not int or not 0<=r["arm"]<len(arms)
                       or type(r["charge"]) is not int or not 0<r["charge"]<=RESERVE
                       or type(r["settled"]) is not bool
                       or (not r["settled"] and r["charge"]!=RESERVE) for r in rows)
                or sum(r["charge"] for r in rows)>self.identity["limit"]):
            raise Denied("Invalid ledger state")
        return version,s

    def begin(self,pair):
        version,s=self.read()
        i=len(s["arms"])
        if i>=len(self.order) or pair!=self.order[i] or (i and s["arms"][-1]["state"]!="complete"):
            raise Denied("Unplanned, duplicate, or out-of-order arm")
        s["arms"].append(dict(pair=pair,state="active"))
        self.store.save(version,s)
        return i

    def final(self,i,status):
        version,s=self.read()
        if type(i) is not int or i<0 or i!=len(s["arms"])-1 or s["arms"][i]["state"]!="active":
            raise Denied("Arm attempt is not active")
        if status not in ("complete","execution_token_cap","execution_transport_failure"):
            raise Denied("Unknown execution outcome")
        if status=="complete" and any(not r["settled"] for r in s["rows"]):
            raise Denied("Cannot complete with unresolved reservation")
        s["arms"][i]["state"]=status
        self.store.save(version,s)

    def account(self,i,payload,send,*,retry_count):
        allow(payload)
        version,s=self.read()
        if (retry_count!="0" or type(i) is not int or i<0 or i!=len(s["arms"])-1 or s["arms"][i]["state"]!="active"
                or any(not r["settled"] for r in s["rows"])):
            raise Denied("Retry, inactive arm, or unresolved request")
        if sum(r["charge"] for r in s["rows"])+RESERVE>self.identity["limit"]:
            self.final(i,"execution_token_cap")
            raise Denied("Reservation would exceed cumulative cap")
        j=len(s["rows"])
        reservation=dict(arm=i,charge=RESERVE,settled=False)
        s["rows"].append(reservation)
        self.store.save(version,s)
        content=send(payload)
        charge=usage_charge(content)
        version,s=self.read()
        if len(s["rows"])!=j+1 or s["rows"][j]!=reservation:
            raise Denied("Reservation lost before settlement")
        s["rows"][j]=dict(arm=i,charge=charge,settled=True)
        self.store.save(version,s)
        return content

    def summary(self):
        _,s=self.read()
        return dict(plan_id=PLAN,execution_limit_tokens=self.identity["limit"],
                    requests_reserved=len(s["rows"]),requests_settled=sum(r["settled"] for r in s["rows"]),
                    conservative_tokens=sum(r["charge"] for r in s["rows"]),arms=s["arms"])


@contextmanager
def gateway(ledger,index,fixture_send):
    """Loopback, one isolated arm capability; callers have zero retries."""
    key=secrets.token_urlsafe(32)

    class Handler(BaseHTTPRequestHandler):
        def log_message(self,*args):
            pass

        def reply(self,status,obj):
            body=json.dumps(obj).encode()
            self.send_response(status)
            self.send_header("Content-Type","application/json")
            self.send_header("Content-Length",str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def do_POST(self):
            if (self.path!="/v1/chat/completions"
                    or not secrets.compare_digest(self.headers.get("Authorization",""),"Bearer "+key)):
                return self.reply(403,{"error":{"message":"Invalid arm route"}})
            try:
                size=int(self.headers["Content-Length"])
                if not 0<size<=32*1024*1024:
                    raise Denied("Invalid request length")
                request=json.loads(self.rfile.read(size))
                result=ledger.account(index,request,fixture_send,
                                      retry_count=self.headers.get("x-stainless-retry-count"))
            except Exception:
                try:
                    ledger.final(index,"execution_transport_failure")
                except Denied:
                    pass # Preserve explicit execution_token_cap or deny inactive arm.
                return self.reply(429,{"error":{"message":"Execution guard denied further dispatch"}})
            self.reply(200,result)

    with HTTPServer(("127.0.0.1",0),Handler) as server:
        thread=Thread(target=server.serve_forever,kwargs={"poll_interval":0.1},daemon=True)
        thread.start()
        try:
            yield f"http://127.0.0.1:{server.server_port}/v1",key
        finally:
            server.shutdown()
            thread.join()
