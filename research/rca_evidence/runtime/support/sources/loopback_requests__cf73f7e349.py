"""Exercise the same causal event matcher using real local loopback processes."""

import argparse
from contextlib import ExitStack
from datetime import datetime, timezone
from hashlib import sha256
from http.client import HTTPConnection
from pathlib import Path
import os
import json
import secrets
import socket
import subprocess
import sys
import time

from verify_requests import qualify_observed_chain, need

HERE = Path(__file__).resolve().parent
OUT = HERE / "loopback_observations"
HOST = "127.0.0.1"
SCENARIOS = (("downstream-before", "/run"), ("upstream-before", "/upstream"),
             ("downstream-after", "/run"), ("upstream-after", "/upstream"))


def now():
    return datetime.now(timezone.utc).isoformat()


def fingerprint(path):
    return sha256(path.read_bytes()).hexdigest()


def save(path, data):
    with path.open("x", encoding="utf-8") as output:
        json.dump(data, output, ensure_ascii=False, indent=2)
        output.write("\n")


def read(path):
    return json.loads(path.read_text(encoding="utf-8"))


def prepare():
    OUT.mkdir(exist_ok=False)
    inputs = (Path(__file__), HERE / "lab_http.py", HERE / "verify_requests.py", HERE / "回环请求协议.md")
    save(OUT / "plan.json", {"inputs": {str(p): fingerprint(p) for p in inputs}, "isolated_address": HOST,
                             "cases": SCENARIOS, "new_models": 0, "platform": "loopback_processes"})


def checked():
    plan = read(OUT / "plan.json")
    need(all(fingerprint(Path(p)) == digest for p, digest in plan["inputs"].items()), "Frozen fallback inputs changed")
    return plan


def request(port, path, request_id=None):
    connection = HTTPConnection(HOST, port, timeout=9)
    initial = now()
    try:
        headers = {"X-Request-ID": request_id} if request_id else {}
        connection.request("GET", path, headers=headers)
        reply = connection.getresponse()
        body = reply.read().decode()
        return {"request_id": request_id, "path": path, "started_at": initial,
                "completed_at": now(), "status": reply.status, "body": body}
    finally:
        connection.close()


def capture():
    checked()
    active = []

    def start(app, config):
        log = OUT / f"{app}.jsonl"
        uid = secrets.token_hex(12)
        environment = os.environ.copy()
        environment.update({"ROLE": app, "PORT": "0", "POD_UID": uid, "LISTEN_HOST": HOST, **config})
        with log.open("x", encoding="utf-8") as f:
            child = subprocess.Popen([sys.executable, "-B", str(HERE / "lab_http.py")], env=environment,
                                     stdout=f, stderr=subprocess.STDOUT,
                                     creationflags=subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0)
        active.append(child)
        for _ in range(100):
            need(child.poll() is None, f"{app} test process exited")
            lines = log.read_text(encoding="utf-8").splitlines()
            if lines:
                hello = json.loads(lines[0])
                need(hello["event"] == "listener" and hello["instance_id"] == uid, "Unexpected listener identity")
                return {"name": app, "id": uid, "port": hello["port"], "source": str(log), "pid": child.pid}
            time.sleep(0.1)
        raise ValueError("A localhost test process did not start")

    def reserve(stack):
        sock = stack.enter_context(socket.socket())
        if os.name == "nt":
            sock.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
        sock.bind((HOST, 0))
        return sock.getsockname()[1]

    def metadata(processes):
        state = {app: json.loads(request(proc["port"], "/evidence")["body"]) for app, proc in processes.items()}
        need(all(data["instance_id"] == processes[app]["id"] and data["address"] == [HOST, processes[app]["port"]]
                 and data["process_id"] == processes[app]["pid"] for app, data in state.items()), "Different live listener")
        return state

    def collect(label, mode, processes):
        before = metadata(processes)
        client = request(processes["frontend"]["port"], mode, secrets.token_hex(12))
        after = metadata(processes)
        logs = {app: Path(data["source"]).read_text(encoding="utf-8") for app, data in processes.items()}
        save(OUT / f"{label}.json", {"before": before, "after": after, "client": client,
                                    "log_sources": {app: p["id"] for app, p in processes.items()}, "raw_logs": logs})
        print(f"Captured {label}: HTTP {client['status']}", flush=True)

    try:
        with ExitStack() as stack:
            excluded_catalog_port = reserve(stack)
            excluded_checkout_port = reserve(stack)
            catalog = start("catalog", {})
            setting = OUT / "checkout_target.txt"
            setting.write_text(f"{HOST}:{excluded_catalog_port}", encoding="utf-8")
            checkout = start("checkout", {"TARGET_ADDRESS_FILE": str(setting)})
            front = start("frontend", {"CHECKOUT_ADDRESS": f"{HOST}:{checkout['port']}",
                                       "UPSTREAM_BAD_ADDRESS": f"{HOST}:{excluded_checkout_port}"})
            processes = {"frontend": front, "checkout": checkout, "catalog": catalog}
            for label, path in SCENARIOS[:2]:
                collect(label, path, processes)
            setting.write_text(f"{HOST}:{catalog['port']}", encoding="utf-8")
            for label, path in SCENARIOS[2:]:
                collect(label, path, processes)
    finally:
        for child in reversed(active):
            if child.poll() is None:
                child.terminate()
            child.wait(timeout=10)
        save(OUT / "cleanup.json", {"started": len(active), "stopped": sum(p.poll() is not None for p in active)})


def bindings(observed):
    return {name: {"pod": value["instance_id"], "pod_uid": value["instance_id"],
                   "ip": value["address"][0], "ports": [value["address"][1]],
                   "env": {"TARGET_ADDRESS": value["target_address"]} if value["target_address"] else {}}
            for name, value in observed.items()}


def verify():
    checked()
    raw = {label: read(OUT / f"{label}.json") for label, _ in SCENARIOS}
    roots = {label: qualify_observed_chain(run, bindings(run["before"]), bindings(run["after"]))
             for label, run in raw.items()}
    expected = ("same_request_mismatched_port", "separate_upstream_failure", "same_request_chain_success", "separate_upstream_failure")
    need(tuple(row["incident"] for row in roots.values()) == expected, "Unexpected loopback request outcomes")
    bad, repaired = raw["downstream-before"]["before"], raw["downstream-after"]["before"]
    need(bad["frontend"] == repaired["frontend"] and bad["catalog"] == repaired["catalog"]
         and {key for key in bad["checkout"] if bad["checkout"][key] != repaired["checkout"][key]} == {"target_address"},
         "The failure repair altered an unrelated process")
    unrelated = raw["downstream-before"] | {"client": raw["downstream-before"]["client"] | {"request_id": "unrelated"}}
    mismatch = qualify_observed_chain(unrelated, bindings(unrelated["before"]), bindings(unrelated["after"]))
    need(mismatch["snapshot"] == "address_mismatch_verified" and mismatch["incident"] == "unresolved",
         "Unrelated report got linked to verified configuration")
    output = {"platform": "loopback_processes", "decisions": roots, "statuses": {k: v["client"]["status"] for k, v in raw.items()},
              "control": {"wrong_request_id": "unresolved"}, "actual_requests": len(raw), "new_model_calls": 0,
              "hashes": {name: fingerprint(OUT / f"{name}.json") for name in raw}}
    path = OUT / "verification.json"
    if path.is_file():
        need(read(path) == json.loads(json.dumps(output)), "Recorded verification changed")
    else:
        save(path, output)
    print(json.dumps({"statuses": output["statuses"], "decisions": expected}), flush=True)


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("phase", choices=("prepare", "capture", "verify"))
    {"prepare": prepare, "capture": capture, "verify": verify}[p.parse_args().phase]()
