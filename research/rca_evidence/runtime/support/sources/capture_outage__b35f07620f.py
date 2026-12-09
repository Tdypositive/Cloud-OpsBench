"""Collect a controlled default-scheduler outage and recovery on a disposable k3s cluster."""

from argparse import ArgumentParser
from datetime import datetime, timezone
import json
from pathlib import Path
import re
import subprocess
import time


HERE = Path(__file__).resolve().parent
IMAGE = "rancher/k3s:v1.30.14-k3s1"
OBSERVE_SECONDS = 16


def utc_now():
    return datetime.now(timezone.utc).isoformat()


def docker(*args, body=None, timeout=35):
    return subprocess.run(["docker", "--context", "desktop-linux", *args], input=body, encoding="utf-8",
                          capture_output=True, timeout=timeout, check=True).stdout


def api(server, *args, body=None):
    return docker("exec", "-i", server, "kubectl", "--kubeconfig=/etc/rancher/k3s/k3s.yaml",
                  "--request-timeout=8s", *args, body=body, timeout=20)


def wait_for(name, seconds, probe):
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        try:
            value = probe()
        except (subprocess.SubprocessError, ValueError, KeyError):
            value = None
        if value:
            return value
        time.sleep(2)
    raise RuntimeError(f"Timed out waiting for {name}")


def save(folder, stem, data):
    with (folder / f"{stem}.json").open("x", encoding="utf-8") as stream:
        json.dump(data, stream, ensure_ascii=False, indent=2)
        stream.write("\n")


def launch(node, network, run_id, *, disable_scheduler, join=None):
    flags = ["--node-name", node, "--disable", "traefik,servicelb,metrics-server,coredns,local-storage",
             "--disable-network-policy", "--write-kubeconfig-mode", "600"]
    if disable_scheduler:
        flags.append("--disable-scheduler")
    flags.extend(join if join else ["--cluster-init"])
    docker("run", "-d", "--pull", "never", "--privileged", "--name", node, "--hostname", node, "--network", network,
           "--label", f"codex.rca.run={run_id}", IMAGE, "server", *flags)


def inspect_members(nodes, run_id):
    containers = json.loads(docker("inspect", *nodes))
    members = []
    for item in containers:
        config, state = item["Config"], item["State"]
        if config["Labels"].get("codex.rca.run") != run_id or config["Cmd"][0] != "server":
            raise RuntimeError("Container is outside the experiment scope")
        members.append({"node": config["Hostname"], "id": item["Id"], "image": item["Image"],
                        "disable_scheduler": "--disable-scheduler" in config["Cmd"],
                        "state": {key: state[key] for key in ("Running", "Status", "StartedAt", "FinishedAt")}})
    return {"observed_utc": utc_now(), "members": members}


def lease(server):
    return json.loads(api(server, "-n", "kube-system", "get", "lease", "kube-scheduler", "-o", "json"))


def events(server, uid):
    return json.loads(api(server, "get", "events", "--field-selector", f"involvedObject.uid={uid}", "-o", "json"))


def observe(server, probe, uid):
    return {"started_utc": utc_now(), "api_ready": api(server, "get", "--raw=/readyz").strip() == "ok",
            "pod": json.loads(api(server, "get", "pod", probe, "-o", "json")), "events": events(server, uid),
            "lease": lease(server), "finished_utc": utc_now()}


def clean(nodes, network, run_id):
    owned = set(docker("ps", "--all", "--filter", f"label=codex.rca.run={run_id}", "--format", "{{.Names}}").splitlines())
    for node in nodes:
        if node in owned:
            docker("rm", "-f", "-v", node)
    docker("network", "rm", network)


def capture(run_id):
    base = f"rca-outage-{run_id}"
    nodes = [f"{base}-{suffix}" for suffix in "abc"]
    provider, observer, _ = nodes
    network = f"{base}-net"
    run = HERE / "results" / run_id
    run.mkdir(parents=True, exist_ok=False)
    save(run, "plan", {"run": run_id, "image": IMAGE, "image_id": docker("image", "inspect", IMAGE, "--format", "{{.Id}}").strip(),
                       "members": nodes, "network": network, "expected_enabled_members": [provider],
                       "observation_seconds": OBSERVE_SECONDS, "namespace": "default", "scheduler": "default-scheduler",
                       "lease": "kube-system/kube-scheduler", "frozen_utc": utc_now()})
    docker("network", "create", "--label", f"codex.rca.run={run_id}", network)
    try:
        launch(provider, network, run_id, disable_scheduler=False)
        wait_for("initial Kubernetes API", 100, lambda: api(provider, "get", "--raw=/readyz").strip() == "ok")
        token = docker("exec", provider, "cat", "/var/lib/rancher/k3s/server/node-token").strip()
        for node in nodes[1:]:
            launch(node, network, run_id, disable_scheduler=True, join=["--server", f"https://{provider}:6443", "--token", token])
            wait_for("joining Kubernetes API", 100, lambda: api(node, "get", "--raw=/readyz").strip() == "ok")

        def ready_nodes():
            data = json.loads(api(observer, "get", "nodes", "-o", "json"))
            ready = {item["metadata"]["name"] for item in data["items"] if any(
                row["type"] == "Ready" and row["status"] == "True" for row in item["status"]["conditions"])}
            return data if ready == set(nodes) else None

        node_snapshot = wait_for("three ready lab members", 100, ready_nodes)
        initial_lease = wait_for("sole provider elected", 45, lambda: lease(observer))
        inventory = json.loads(api(observer, "get", "pods", "--all-namespaces", "-o", "json"))
        save(run, "before", {"nodes": node_snapshot, "inventory": inventory, "lease": initial_lease,
                             "runtime": inspect_members(nodes, run_id)})
        docker("stop", "--time", "10", provider, timeout=30)
        save(run, "stopped", inspect_members(nodes, run_id))
        wait_for("Kubernetes API after provider stop", 45, lambda: api(observer, "get", "--raw=/readyz").strip() == "ok")
        probe = f"{base}-probe"
        manifest = {"apiVersion": "v1", "kind": "Pod", "metadata": {"name": probe, "namespace": "default"},
                    "spec": {"schedulerName": "default-scheduler", "restartPolicy": "Never",
                             "containers": [{"name": "pause", "image": "rancher/mirrored-pause:3.6"}]}}
        created = json.loads(api(observer, "create", "-f", "-", "-o", "json", body=json.dumps(manifest)))
        uid = created["metadata"]["uid"]
        save(run, "probe", {"requested": manifest, "created": created, "api_observer": observer})
        save(run, "pending-first", observe(observer, probe, uid))
        print("API remained available and accepted the probe. Observing the no-provider window.", flush=True)
        time.sleep(OBSERVE_SECONDS)
        save(run, "pending-last", observe(observer, probe, uid))
        save(run, "before-restart", inspect_members(nodes, run_id))
        docker("start", provider)

        def recovered():
            read = observe(observer, probe, uid)
            if read["pod"]["spec"].get("nodeName") and any(row.get("reason") == "Scheduled" for row in read["events"]["items"]):
                return read

        recovery = wait_for("assignment of the same probe by the restarted provider", 100, recovered)
        save(run, "recovered", recovery | {"runtime": inspect_members(nodes, run_id)})
        print(f"Collected raw outage and recovery evidence in {run}", flush=True)
    finally:
        clean(nodes, network, run_id)


if __name__ == "__main__":
    parser = ArgumentParser()
    parser.add_argument("run_id")
    args = parser.parse_args()
    if not re.fullmatch(r"[a-z0-9]{6,16}", args.run_id):
        parser.error("Use a unique 6–16 character lowercase run ID.")
    try:
        capture(args.run_id)
    except subprocess.CalledProcessError as failure:
        parser.exit(1, f"Docker command failed ({failure.returncode}). Arguments withheld because they may include the lab join credential.\n")
