"""Payment gate external to the frozen diagnostic revision (standard SDK stays unchanged)."""
import base64
from contextlib import contextmanager
from hashlib import sha256
from http.server import BaseHTTPRequestHandler, HTTPServer
import json
import os
from pathlib import Path
import secrets
import subprocess
import sys
from threading import Thread
from urllib.parse import quote
import uuid

import httpx

REPO = "Tdypositive/Cloud-OpsBench"
BRANCH = "research/rca-candidate-live-25-27-guarded"
PLAN = "c0969d3588a272d133c3e197e4002eb8f41ddea6d90e58f8fc88a5e413e8dcf0"
FROZEN = "5394bfbc6ce1e68a5cabe7531c6feef76af2757c"
GATE_PATH = ".github/rca-candidate-budget-" + PLAN + ".json"
ENDPOINT = "https://dashscope.aliyuncs.com/compatible-mode/v1/chat/completions"
MODEL = "qwen3.8-flash"
LIMIT = 2_000_000
# Beijing published maxima; count chain-of-thought separately even if in output.
IN_MAX, OUT_MAX, THOUGHT_MAX = 991_808, 131_072, 262_144
RESERVE = IN_MAX + OUT_MAX + THOUGHT_MAX


class Denied(RuntimeError):
    pass


class Ledger:
    def __init__(self, client, owner, path=GATE_PATH):
        self.client, self.owner = client, owner
        self.url = "https://api.github.com/repos/" + REPO + "/contents/" + quote(path, safe="/")

    def read(self):
        r = self.client.get(self.url, params={"ref": BRANCH})
        if r.status_code != 200:
            raise Denied("Ledger read unavailable")
        blob = r.json()
        if blob.get("encoding") != "base64" or not blob.get("sha"):
            raise Denied("Unexpected ledger payload")
        x = json.loads(base64.b64decode(blob["content"]))
        if x.get("plan") != PLAN or x.get("owner") != self.owner or x.get("limit") != LIMIT:
            raise Denied("Ledger owner or plan mismatched")
        rows = x.get("entries")
        if not isinstance(rows, list):
            raise Denied("Invalid ledger rows")
        ids = set()
        for e in rows:
            if (set(e) != {"id", "charge", "settled"} or not isinstance(e["id"], str)
                    or e["id"] in ids or type(e["settled"]) is not bool
                    or type(e["charge"]) is not int or not 0 < e["charge"] <= RESERVE
                    or (not e["settled"] and e["charge"] != RESERVE)):
                raise Denied("Invalid ledger entry")
            ids.add(e["id"])
        if sum(e["charge"] for e in rows) > LIMIT:
            raise Denied("Invalid ledger total")
        return blob["sha"], x

    def write(self, data, previous=None):
        payload = dict(branch=BRANCH, message="Record scoped CDEA experiment budget",
            content=base64.b64encode(json.dumps(data, sort_keys=True).encode()).decode())
        if previous is not None:
            payload["sha"] = previous
        r = self.client.put(self.url, json=payload)
        if r.status_code != (201 if previous is None else 200):
            raise Denied("Ledger write not confirmed; no retry")

    def claim(self):
        # Never acquire an existing claim, even if owned by the same run.
        self.write(dict(plan=PLAN, owner=self.owner, limit=LIMIT, entries=[]))

    def account(self, payload, send):
        allow(payload)
        previous, data = self.read()
        rows = data["entries"]
        if any(not e["settled"] for e in rows):
            raise Denied("Previous request is unresolved")
        if sum(e["charge"] for e in rows) + RESERVE > LIMIT:
            raise Denied("Remaining limit cannot cover a full request reservation")
        key = uuid.uuid4().hex
        rows.append(dict(id=key, charge=RESERVE, settled=False))
        self.write(data, previous)
        response, content = send(payload)   # The only billable boundary. No retries.
        charge = usage_charge(content["usage"])
        previous, data = self.read()
        row = next((e for e in data["entries"] if e["id"] == key), None)
        if row != dict(id=key, charge=RESERVE, settled=False):
            raise Denied("Reservation changed before settlement")
        row.update(charge=charge, settled=True)
        self.write(data, previous)
        return response

    def summary(self):
        entries = self.read()[1]["entries"]
        return dict(requests_reserved=len(entries), settled=sum(e["settled"] for e in entries),
            conservative_tokens=sum(e["charge"] for e in entries), limit=LIMIT, plan=PLAN)


def allow(p):
    if not isinstance(p, dict) or set(p) - {
        "model", "messages", "temperature", "max_tokens", "response_format", "stream", "n"
    }:
        raise Denied("Unrecognized request shape")
    msgs = p.get("messages")
    if (p.get("model") != MODEL or type(p.get("temperature")) not in (int, float)
            or p.get("temperature") != 0.0 or type(p.get("max_tokens")) is not int
            or p.get("max_tokens") != 4096
            or p.get("stream", False) is not False or type(p.get("n", 1)) is not int or p.get("n", 1) != 1
            or not isinstance(msgs, list) or len(msgs) != 1 or not isinstance(msgs[0], dict)
            or set(msgs[0]) != {"role", "content"} or msgs[0]["role"] != "user"
            or not isinstance(msgs[0]["content"], str)
            or p.get("response_format") not in (None, {"type": "json_object"})):
        raise Denied("Request differs from frozen CDEA diagnostic route")


def usage_charge(u):
    p, c, t, r = (u.get("prompt_tokens"), u.get("completion_tokens"), u.get("total_tokens"),
        (u.get("completion_tokens_details") or {}).get("reasoning_tokens"))
    if (any(type(x) is not int or x < 0 for x in (p,c,t,r)) or not 0 < t == p+c
            or p > IN_MAX or c > OUT_MAX or r > THOUGHT_MAX):
        raise Denied("Incomplete or unexpected provider usage; full reservation retained")
    return t+r


@contextmanager
def gateway(ledger, sender):
    key = secrets.token_urlsafe(36)
    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def reply(self, status, body):
            self.send_response(status)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def do_POST(self):
            if (self.path != "/v1/chat/completions"
                    or not secrets.compare_digest(self.headers.get("Authorization", ""), "Bearer "+key)):
                return self.reply(403, b'{"error":{"message":"Unauthorized diagnostic route"}}')
            if self.server.closed_to_requests:
                return self.reply(429, b'{"error":{"message":"Budget gate closed"}}')
            try:
                size = int(self.headers["Content-Length"])
                if not 0 < size <= 32 * 1024 * 1024:
                    raise Denied("Unsupported request length")
                payload = json.loads(self.rfile.read(size))
                body = ledger.account(payload, sender)
            except Exception:
                # Any malformed or ambiguous result freezes further dispatch this run.
                self.server.closed_to_requests = True
                return self.reply(429, b'{"error":{"message":"Guard stopped before further dispatch"}}')
            self.reply(200, body)

    with HTTPServer(("127.0.0.1", 0), Handler) as server:
        server.closed_to_requests = False
        t = Thread(target=server.serve_forever, kwargs={"poll_interval": 0.1}, daemon=True)
        t.start()
        try:
            yield "http://127.0.0.1:"+str(server.server_port)+"/v1", key
        finally:
            server.shutdown()
            t.join()


def make_client(token, *, timeout=10):
    return httpx.Client(headers={"Authorization": "Bearer "+token}, timeout=timeout,
        follow_redirects=False, trust_env=False, transport=httpx.HTTPTransport(retries=0))


def ensure_event():
    if (os.environ.get("GITHUB_REPOSITORY") != REPO or os.environ.get("GITHUB_REF") != "refs/heads/"+BRANCH
            or os.environ.get("GITHUB_RUN_ATTEMPT") != "1"
            or os.environ.get("GITHUB_EVENT_NAME") != "push"
            or not os.environ.get("GITHUB_RUN_ID","").isdigit()):
        raise Denied("Not the designated first workflow attempt")


def live(workdir, plan_path, output):
    ensure_event()
    vcs = subprocess.check_output(["git","-C",str(workdir),"rev-parse","HEAD"], text=True).strip()
    raw = json.loads(plan_path.read_bytes())
    verified = {k:v for k,v in raw.items() if k!="plan_id"}
    digest = sha256(json.dumps(verified,sort_keys=True,separators=(",",":"),ensure_ascii=False).encode()).hexdigest()
    if vcs != FROZEN or raw.get("plan_id") != PLAN or digest != PLAN or output.exists():
        raise Denied("Frozen launch identity does not match")
    provider = os.environ.pop("CDEA_PROVIDER_SECRET", "")
    git = os.environ.pop("CDEA_LEDGER_TOKEN", "")
    if not provider.strip() or not git.strip() or provider == git:
        raise Denied("Separate provider and ledger credentials required")
    # Native worker has nothing with which to contact the provider directly.
    child_env = {k:v for k,v in os.environ.items() if k in ("PATH","HOME","LANG","LC_ALL","TMPDIR")}
    private_console = output.parent/"diagnostic-console.private"
    worker = workdir/"research/rca_evidence/runtime/native_main_experiment.py"
    with make_client(git) as github, make_client(provider, timeout=290) as cloud:
        ledger = Ledger(github, os.environ["GITHUB_RUN_ID"])
        ledger.claim()
        def send(payload):
            response = cloud.post(ENDPOINT, json=payload)
            response.raise_for_status()
            content = response.json()
            return response.content, content
        try:
            with gateway(ledger,send) as (endpoint,key), private_console.open("xb") as private:
                env = dict(child_env, RCA_API_KEY=key, RCA_API_BASE=endpoint)
                subprocess.run([sys.executable, "-u", str(worker), "run",
                    "--plan",str(plan_path),"--output",str(output), "--authorize-live"],
                    env=env, cwd=workdir, stdout=private, stderr=subprocess.STDOUT,
                    timeout=3000, check=True)
        finally:
            summary = ledger.summary()
            (output.parent/"budget-summary.json").write_text(json.dumps(summary))
            print(json.dumps(summary),flush=True)


if __name__ == "__main__":
    try:
        if len(sys.argv) == 3 and sys.argv[1] == "ensure-empty":
            ensure_event()
            with make_client(os.environ.pop("CDEA_LEDGER_TOKEN")) as git:
                l=Ledger(git,os.environ["GITHUB_RUN_ID"])
                if git.get(l.url,params={"ref":BRANCH}).status_code!=404:
                    raise Denied("Existing execution claim")
        elif len(sys.argv) == 5 and sys.argv[1] == "live":
            live(*[Path(v).resolve() for v in sys.argv[2:]])
        else:
            raise Denied("Unknown command")
    except Exception:
        # Never send credentials or request/response bytes into GitHub logs.
        sys.exit("Guarded experiment stopped; inspect the sanitized workflow and budget summary.")
