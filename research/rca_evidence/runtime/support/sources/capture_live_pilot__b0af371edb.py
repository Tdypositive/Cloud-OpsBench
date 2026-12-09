"""Collect one genuine quota failure and one recovery on a fresh kind cluster."""

import argparse
from datetime import datetime, timedelta, timezone
from http.server import BaseHTTPRequestHandler, HTTPServer
import json
from pathlib import Path
import re
import subprocess
from threading import Thread
import time
from urllib.error import HTTPError
from urllib.request import urlopen
from uuid import uuid4


NAMESPACE = "rca-pilot"
LABELS = {"app": "catalog"}


def utc_now():
    return datetime.now(timezone.utc)


def save(path, obj):
    with path.open("x", encoding="utf-8") as handle:
        json.dump(obj, handle, indent=2, ensure_ascii=False)
        handle.write("\n")


def run(output, cluster):
    kubectl = ["kubectl", "--kubeconfig", str(output / "kubeconfig"), "--context", f"kind-{cluster}",
               "--request-timeout=15s"]

    def command(args, *, body=None, timeout=25, check=True):
        result = subprocess.run(kubectl + args, input=json.dumps(body) if body is not None else None,
                                text=True, encoding="utf-8", capture_output=True, timeout=timeout)
        if check and result.returncode:
            raise RuntimeError(f"{args[:3]}: {result.stderr.strip()}")
        return result

    def create(version, kind, name, spec):
        return command(["create", "-f", "-"], body={"apiVersion": version, "kind": kind,
                       "metadata": {"name": name, "namespace": NAMESPACE}, "spec": spec})

    def get(*args):
        return json.loads(command(["-n", NAMESPACE, "get", *args, "-o", "json"]).stdout)

    def await_condition(read, condition, seconds):
        deadline = time.monotonic() + seconds
        while True:
            value = read()
            if condition(value):
                return value
            if time.monotonic() >= deadline:
                raise RuntimeError(f"Timed out waiting for cluster object: {json.dumps(value)[:1600]}")
            time.sleep(1)

    def bracketed_request(phase):
        request_id = uuid4().hex
        observation = {}

        class Frontend(BaseHTTPRequestHandler):
            def do_GET(self):
                incoming = re.fullmatch(r"/requests/([a-f0-9]{32})", self.path)
                if not incoming:
                    self.send_error(400)
                    return
                observed_id = incoming[1]
                backend = f"/api/v1/namespaces/{NAMESPACE}/services/catalog:http/proxy/hostname?rca_request={observed_id}"
                observation["received_request_id"] = observed_id
                observation["proxy_uri"] = backend
                observation["proxy_started"] = utc_now().isoformat()
                result = command(["get", "--raw", backend], check=False)
                observation.update(proxy_finished=utc_now().isoformat(), proxy_returncode=result.returncode,
                                   proxy_stdout=result.stdout.strip(), proxy_stderr=result.stderr.strip())
                is_empty = 'no endpoints available for service' in result.stderr.lower()
                status = 200 if result.returncode == 0 else 503 if is_empty else 502
                self.send_response(status)
                self.end_headers()
                self.wfile.write((result.stdout or result.stderr).encode("utf-8"))

            def log_message(self, *_args):
                return

        before_at = utc_now().isoformat()
        before = get("endpoints", "catalog")
        after_before_at = utc_now().isoformat()
        report_start = utc_now()
        report = {"reference": f"driver-{request_id}", "target": "app/frontend", "namespace": NAMESPACE,
                  "request_id": request_id, "window_start": report_start.isoformat(),
                  "window_end": (report_start + timedelta(seconds=30)).isoformat()}
        save(output / f"{phase}-report.json", report)
        with HTTPServer(("127.0.0.1", 0), Frontend) as server:
            server.timeout = 30
            worker = Thread(target=server.handle_request, daemon=True)
            worker.start()
            try:
                with urlopen(f"http://127.0.0.1:{server.server_port}/requests/{request_id}", timeout=25) as reply:
                    client_status = reply.status
                    client_body = reply.read().decode("utf-8")
            except HTTPError as error:
                client_status = error.code
                client_body = error.read().decode("utf-8")
            worker.join(timeout=1)
        after_started = utc_now().isoformat()
        after = get("endpoints", "catalog")
        evidence = {"before_read_started": before_at, "before_read_finished": after_before_at, "before": before,
                    "after_read_started": after_started, "after_read_finished": utc_now().isoformat(), "after": after,
                    "frontend_http_status": client_status, "frontend_body": client_body, "frontend_observation": observation,
                    "service": get("service", "catalog"), "deployment": get("deployment", "catalog"),
                    "replicasets": get("replicasets", "-l", "app=catalog"), "quota": get("resourcequota", "pod-cap")}
        save(output / f"{phase}-observations.json", evidence)
        return client_status

    try:
        command(["create", "namespace", NAMESPACE])
        create("v1", "ResourceQuota", "pod-cap", {"hard": {"pods": "0"}})
        await_condition(lambda: get("resourcequota", "pod-cap"),
                        lambda obj: obj.get("status", {}).get("hard", {}).get("pods") == "0", 55)
        create("v1", "Service", "catalog", {"selector": LABELS, "ports": [
            {"name": "http", "port": 80, "targetPort": 8080}]})
        create("apps/v1", "Deployment", "catalog", {"replicas": 1, "selector": {"matchLabels": LABELS},
               "template": {"metadata": {"labels": LABELS}, "spec": {"containers": [
                   {"name": "http", "image": "registry.k8s.io/e2e-test-images/agnhost:2.45",
                    "args": ["netexec", "--http-port=8080"],
                    "ports": [{"containerPort": 8080}],
                    "readinessProbe": {"httpGet": {"path": "/hostname", "port": 8080}, "periodSeconds": 2}}]}}})
        await_condition(lambda: get("replicasets", "-l", "app=catalog"),
                        lambda obj: any(cond.get("reason") == "FailedCreate" and "exceeded quota" in cond.get("message", "")
                                        for item in obj["items"] for cond in item.get("status", {}).get("conditions", [])), 65)
        await_condition(lambda: get("endpoints"), lambda obj: any(item["metadata"]["name"] == "catalog"
                                                                 for item in obj["items"]), 45)
        if bracketed_request("blocked") != 503:
            raise RuntimeError("Expected a real no-endpoints service-proxy failure")

        quota_patch = json.dumps({"spec": {"hard": {"pods": "1"}}})
        command(["-n", NAMESPACE, "patch", "resourcequota", "pod-cap", "--type=merge", "--patch", quota_patch])
        command(["-n", NAMESPACE, "rollout", "status", "deployment/catalog", "--timeout=180s"], timeout=195)
        await_condition(lambda: get("endpoints", "catalog"),
                        lambda obj: any(row.get("addresses") for row in obj.get("subsets", [])), 45)
        if bracketed_request("recovered") != 200:
            raise RuntimeError("Expected the same backend to serve a fresh request after recovery")
    finally:
        audit_file = output / "apiserver-audit.jsonl"
        subprocess.run(["docker", "cp",
                        f"{cluster}-control-plane:/var/log/rca-audit/audit.log", str(audit_file)], check=True, timeout=20)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--cluster", required=True)
    parser.add_argument("--output", type=Path, required=True)
    config = parser.parse_args()
    run(config.output.resolve(), config.cluster)
