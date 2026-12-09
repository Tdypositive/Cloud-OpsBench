"""Run the validated request collector in a new local k3s cluster using cached images."""

from argparse import ArgumentParser
import json
from pathlib import Path
import re
import subprocess
import sys
import tempfile
import time
from types import SimpleNamespace
from unittest.mock import patch
from uuid import uuid4


HERE = Path(__file__).resolve().parent
SOURCE = HERE.parents[1] / "GitHub研究分支预实验/跨对象归因预实验/真实集群采集"
sys.path.insert(0, str(SOURCE))
import capture_live_pilot as collector


K3S = "rancher/k3s:v1.30.14-k3s1"
APP = "python:3.12-slim"
PAUSE = "rancher/mirrored-pause:3.6"
DOCKER = ["docker", "--context", "desktop-linux"]
KUBE = ["kubectl", "--kubeconfig=/etc/rancher/k3s/k3s.yaml", "--request-timeout=15s"]
SERVER = ("import http.server,socket; http.server.SimpleHTTPRequestHandler.do_GET=lambda s: "
          "(s.send_response(200),s.end_headers(),s.wfile.write(socket.gethostname().encode())); "
          "http.server.HTTPServer(('0.0.0.0',8080),http.server.SimpleHTTPRequestHandler).serve_forever()")


def docker(*args, timeout=45):
    return subprocess.run(DOCKER + list(args), encoding="utf-8", capture_output=True, check=True, timeout=timeout).stdout


def ready(container):
    until = time.monotonic() + 105
    while time.monotonic() < until:
        try:
            if docker("exec", container, *KUBE, "get", "--raw=/readyz", timeout=18).strip() == "ok":
                return
        except (subprocess.SubprocessError, OSError):
            pass
        time.sleep(2)
    raise RuntimeError("New lab API did not become ready")


def collect(run):
    folder = HERE / "captures" / run
    folder.mkdir(parents=True, exist_ok=False)
    name = f"rca-receipt-{run}"
    container, network = name + "-control-plane", name + "-net"
    collector.save(folder / "capture_plan.json", {"run": run, "collector": "k3s-local-adapter", "images": [K3S, APP, PAUSE],
                                                  "namespace": "receipt-pilot"})
    docker("network", "create", "--label", f"codex.rca.run={run}", network)
    try:
        docker("create", "--pull", "never", "--privileged", "--name", container, "--hostname", container,
               "--network", network, "--label", f"codex.rca.run={run}", K3S, "server",
               "--disable", "traefik,servicelb,metrics-server,coredns,local-storage", "--disable-network-policy",
               "--kube-apiserver-arg", "audit-policy-file=/audit-policy.yaml",
               "--kube-apiserver-arg", "audit-log-path=/var/log/rca-audit/audit.log")
        policy = folder / "audit-policy.yaml"
        text = (SOURCE / "audit-policy.yaml").read_text(encoding="utf-8")
        policy.write_text(text.replace('  - level: None', '  - level: Metadata\n    verbs: ["get"]\n    resources:\n'
                                       '      - group: ""\n        resources: ["endpoints"]\n  - level: None'), encoding="utf-8")
        docker("cp", str(policy), f"{container}:/audit-policy.yaml")
        docker("start", container)
        ready(container)
        temporary = Path(tempfile.gettempdir()).resolve() / f"{name}-images.tar"
        if temporary.is_file():
            raise FileExistsError("Lab image staging name already exists")
        try:
            docker("save", "--platform=linux/amd64", "-o", str(temporary), APP, PAUSE, timeout=100)
            docker("cp", str(temporary), f"{container}:/tmp/rca-lab-images.tar", timeout=100)
            docker("exec", container, "ctr", "-n", "k8s.io", "images", "import", "--platform", "linux/amd64",
                   "/tmp/rca-lab-images.tar", timeout=100)
        finally:
            temporary.unlink(missing_ok=True)

        def operate(args, **kwargs):
            if args[0] == "kubectl":
                tail = args[6:]
                if tail == ["-n", "receipt-pilot", "get", "endpoints", "catalog", "-o", "json"]:
                    observation_id = uuid4().hex
                    uri = f"/api/v1/namespaces/receipt-pilot/endpoints/catalog?rca_observation={observation_id}"
                    result = subprocess.run(DOCKER + ["exec", "-i", container, *KUBE, "get", "--raw", uri], **kwargs)
                    if result.returncode == 0:
                        result.stdout = json.dumps(json.loads(result.stdout) | {"_capture_audit_read_id": observation_id})
                    return result
                if kwargs.get("input"):
                    spec = json.loads(kwargs["input"])
                    if spec["kind"] == "Deployment":
                        unit, = spec["spec"]["template"]["spec"]["containers"]
                        unit.update(image=APP, imagePullPolicy="Never", command=["python", "-c", SERVER])
                        unit.pop("args", None)
                        kwargs["input"] = json.dumps(spec)
                return subprocess.run(DOCKER + ["exec", "-i", container, *KUBE, *tail], **kwargs)
            if args[:2] == ["docker", "cp"] and args[2].startswith(container + ":"):
                return subprocess.run(DOCKER + args[1:], **kwargs)
            raise ValueError("Collector attempted an unexpected command")

        with patch.object(collector, "subprocess", SimpleNamespace(run=operate)), patch.object(collector, "NAMESPACE", "receipt-pilot"):
            collector.run(folder, name)
        print(f"Collected real 503 and 200 for the independent cluster in {folder}", flush=True)
    finally:
        try:
            names = docker("ps", "--all", "--filter", f"label=codex.rca.run={run}", "--format", "{{.Names}}").splitlines()
            if container in names:
                docker("rm", "-f", "-v", container)
        finally:
            docker("network", "rm", network)


if __name__ == "__main__":
    cli = ArgumentParser()
    cli.add_argument("run")
    value = cli.parse_args().run
    if not re.fullmatch(r"[a-z0-9]{6,20}", value):
        cli.error("Use a unique lower-case lab run ID")
    try:
        collect(value)
    except subprocess.CalledProcessError as error:
        print((error.stderr or str(error)).strip()[:1500], file=sys.stderr)
        raise SystemExit(1)
