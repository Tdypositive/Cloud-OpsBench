"""Small HTTP test workload with observed request and call identities."""

from datetime import datetime, timezone
from http.client import HTTPConnection
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import os
from pathlib import Path
import secrets


ROLE = os.environ["ROLE"]
POD_UID = os.environ["POD_UID"]
PORT = int(os.environ["PORT"])


def now():
    return datetime.now(timezone.utc).isoformat()


def log(event, request_id, **details):
    print(json.dumps({"event": event, "request_id": request_id, "app": ROLE, "pod_uid": POD_UID,
                      "at": now(), **details}), flush=True)


def target_address():
    path = os.environ.get("TARGET_ADDRESS_FILE")
    return Path(path).read_text(encoding="utf-8").strip() if path else os.environ["TARGET_ADDRESS"]


def forward(request_id, parent_call_id, destination, path):
    host, port = destination.rsplit(":", 1)
    call_id = secrets.token_hex(8)
    result = {"call_id": call_id, "parent_call_id": parent_call_id, "host": host, "port": int(port), "path": path}
    log("outbound_start", request_id, **result)
    connection = HTTPConnection(host, int(port), timeout=6 if ROLE == "frontend" else 2.5)
    try:
        connection.request("GET", path, headers={"X-Request-ID": request_id, "X-Parent-Call": call_id})
        reply = connection.getresponse()
        reply.read()
        log("outbound_result", request_id, **result, outcome="http_response", status=reply.status)
        return reply.status
    except OSError as error:
        log("outbound_result", request_id, **result, outcome=type(error).__name__)
        return 503
    finally:
        connection.close()


class Handler(BaseHTTPRequestHandler):
    def do_GET(self):
        if self.path == "/live":
            self.answer(200)
            return
        if self.path == "/evidence" and os.environ.get("LISTEN_HOST") == "127.0.0.1":
            data = {"role": ROLE, "instance_id": POD_UID, "address": list(self.server.server_address),
                    "target_address": target_address() if ROLE == "checkout" else None,
                    "process_id": os.getpid()}
            self.answer(200, json.dumps(data).encode())
            return
        request_id = self.headers.get("X-Request-ID")
        parent = self.headers.get("X-Parent-Call")
        if not request_id:
            self.answer(400)
            return
        log("inbound_start", request_id, parent_call_id=parent, path=self.path)
        if ROLE == "frontend":
            target = "UPSTREAM_BAD_ADDRESS" if self.path == "/upstream" else "CHECKOUT_ADDRESS"
            status = forward(request_id, parent, os.environ[target], "/checkout")
        elif ROLE == "checkout":
            status = forward(request_id, parent, target_address(), "/catalog")
        else:
            status = 200
        log("inbound_result", request_id, parent_call_id=parent, path=self.path, status=status)
        self.answer(status)

    def answer(self, status, payload=None):
        payload = payload if payload is not None else (b"ok" if status == 200 else b"request failed")
        self.send_response(status)
        self.send_header("Content-Length", str(len(payload)))
        self.end_headers()
        self.wfile.write(payload)

    def log_message(self, *_):
        pass


if __name__ == "__main__":
    host = os.environ.get("LISTEN_HOST", "0.0.0.0")
    listener = ThreadingHTTPServer((host, PORT), Handler)
    if host == "127.0.0.1":
        print(json.dumps({"event": "listener", "port": listener.server_address[1], "instance_id": POD_UID}), flush=True)
    listener.serve_forever()
