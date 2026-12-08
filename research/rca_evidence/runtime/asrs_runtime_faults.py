"""Local probe failure verification from one active, bound container.

Do not infer a listener is absent from a declared port, an incorrect timing
configuration from a short interval, or a too-low limit from an OOM hint.
L concerns the captured probe failure and restart/readiness effect only.
"""
import re
import ipaddress

from asrs_decision import Candidate, Finding
from asrs_competitors import exclusion
from asrs_workload import bound_pod, app_pods, top_field
from asrs_scheduling import observed_rows, quantity

LIVE_PROTOCOL = "liveness_probe_incorrect_protocol"
LIVE_PORT = "liveness_probe_incorrect_port"
LIVE_TIMING = "liveness_probe_incorrect_timing"
READY_PROTOCOL = "readiness_probe_incorrect_protocol"
READY_PORT = "readiness_probe_incorrect_port"
MEMORY_LIMIT = "container_memory_limit_too_low"
CAUSES = frozenset({LIVE_PROTOCOL, LIVE_PORT, LIVE_TIMING, READY_PROTOCOL, READY_PORT, MEMORY_LIMIT})


def one(raw, pattern):
    values = re.findall(pattern, raw, re.M)
    return values[0] if len(values) == 1 else None


def probe_config(raw, kind):
    text = one(raw, rf"^[ \t]+{kind}:[ \t]+([^\r\n]+)$")
    if not text:
        return None
    match = re.match(r"(grpc <pod>:|http-get http://:|tcp-socket :)(\d+)(?:/[^ \t]*)?\s", text)
    if not match or not 0 < int(match[2]) <= 65535:
        return None
    protocol = {"grpc <pod>:": "grpc", "http-get http://:": "http", "tcp-socket :": "tcp"}[match[1]]
    return protocol, int(match[2])


def probe_evidence(raw):
    info = {"scope": "captured_probe_effect", "mechanisms": [], "linked": [],
            "port_mismatch_not_listener_absence": True, "timing_causation_unverified": True}
    if top_field(raw, "Status") != "Running":
        return info
    # Reject multi-container views (including sidecars); the event must
    # refer to the one observed container, not a different service.
    containers = re.search(r"(?ms)^Containers:[ \t]*\r?\n(.*?)(?=^[^ \t\r\n][^\r\n]*:|\Z)", raw)
    if not containers:
        return info
    body = containers[1]
    names = re.findall(r"(?m)^  ([a-z0-9][-a-z0-9]*):[ \t]*$", body)
    states = re.findall(r"(?m)^[ \t]+State:[ \t]*(\S+)[ \t]*$", body)
    if len(names) != 1 or states != ["Running"]:
        return info
    port = one(body, r"^[ \t]+Port:[ \t]*(\d+)/TCP[ \t]*$")
    ip = top_field(raw, "IP")
    try:
        if not ip or ipaddress.ip_address(ip).version != 4:
            return info
    except ValueError:
        return info
    live, ready = probe_config(body, "Liveness"), probe_config(body, "Readiness")
    if not port or not live or not ready:
        return info
    port = int(port)
    events = [line for line in raw.splitlines() if re.match(r"\s*Warning\s+Unhealthy\s+", line)]
    restart = one(body, r"^[ \t]+Restart Count:[ \t]*(\d+)[ \t]*$")
    killed = any(re.match(r"\s*Normal\s+Killing\s+", line)
                 and f"Container {names[0]} failed liveness probe, will be restarted" in line
                 for line in raw.splitlines())
    not_ready = (bool(re.search(r"(?m)^[ \t]+Ready:[ \t]*False[ \t]*$", raw))
                 and bool(re.search(r"(?m)^[ \t]+Ready[ \t]+False[ \t]*$", raw)))
    mechanisms, linked = set(), set()
    for kind, config, peer, protocol_cause, port_cause in (
            ("Liveness", live, ready, LIVE_PROTOCOL, LIVE_PORT),
            ("Readiness", ready, live, READY_PROTOCOL, READY_PORT)):
        messages = [line.split(kind + " probe failed:", 1)[1].strip()
                    for line in events if kind + " probe failed:" in line]
        if not messages:
            continue
        addr = re.escape(ip) + ":" + str(config[1])
        malformed = [bool(re.search(r'Get "http://' + addr + r'/[^"]*":', message)
                          and re.search(r"malformed HTTP (?:status code|response)", message))
                     for message in messages]
        effect = (killed and restart is not None and int(restart) > 0 if kind == "Liveness" else not_ready)
        if config == ("http", port) and peer == ("grpc", port) and any(malformed):
            mechanisms.add(protocol_cause)
            if all(malformed) and effect:
                linked.add(protocol_cause)
        # Explicit config disagreement is M only. The other declared port
        # is not a complete listener census, even if this attempt timed out.
        target_failure = any(re.search(r'(?:service "|dial tcp |http://)' + addr + r'(?=["/ :])', msg)
                             and re.search(r"timeout|connection refused|deadline exceeded", msg, re.I)
                             for msg in messages)
        if config[0] == peer[0] and config[1] != port and peer[1] == port and target_failure:
            mechanisms.add(port_cause)
    info.update(mechanisms=sorted(mechanisms), linked=sorted(linked),
                declared_port=port, liveness=list(live), readiness=list(ready),
                restart_count=int(restart) if restart is not None else None,
                liveness_killing_observed=killed, captured_not_ready=not_ready)
    return info


def memory_context(raw):
    # A sandbox OOM hint does not identify a container cgroup limit. Keep
    # the observed memory limit and error separate from causal conclusions.
    match = re.search(r"(?m)^([ \t]+)Limits:[ \t]*\r?\n((?:\1[ \t]+[^\r\n]+\r?\n)+)", raw)
    limit = None
    if match:
        value = one(match[2], r"^[ \t]+memory:[ \t]*(\S+)[ \t]*$")
        if value:
            parsed = quantity(value, "memory")
            if parsed is not None:
                limit = str(parsed)
    return {"memory_limit_bytes": limit,
            "sandbox_oom_hint": bool(re.search(r"(?m)^\s*Warning\s+FailedCreatePodSandBox\b.*container init was OOM-killed", raw)),
            "container_oom_state_observed": bool(re.search(r"(?m)^[ \t]+Reason:[ \t]*OOMKilled[ \t]*$", raw)),
            "causal_limit_attribution": "unverified"}


def runtime_conditions(ledger, proposal):
    cause, target = proposal["root_cause"], proposal["fault_object"]
    identity = f"{cause}@{target}"
    b = m = l = x = Finding()
    info = {"validator": "snapshot_runtime", "link_scope": "captured_probe_effect",
            "coverage": "unverified", "next_checks": [], "coverage_limits": [
                "listener_inventory_unverified", "probe_timing_counterfactual_unverified",
                "oom_cgroup_attribution_unverified"]}
    def finish():
        return Candidate(identity, "snapshot", b, m, l, x), info
    if not target.startswith("app/") or not target[4:]:
        return finish()
    app = target[4:]
    state = "Pending" if cause == MEMORY_LIMIT else "Running"
    names = app_pods(ledger, app, state=state)
    if len(names) != 1:
        return finish()
    b, pod = bound_pod(ledger, app, names[0], observed_rows(ledger), info)
    if not b.positive:
        return finish()
    if cause == MEMORY_LIMIT:
        info["memory_context"] = memory_context(pod)
        return finish()
    evidence = probe_evidence(pod)
    info["probe_context"] = evidence
    # Same-container probe configuration can refute a *numeric port
    # mismatch* predicate at capture. It says nothing about timeout,
    # listener health, previous failures, or another probe.
    if cause in (LIVE_PORT, READY_PORT):
        key = "liveness" if cause == LIVE_PORT else "readiness"
        config = evidence.get(key)
        if config and config[1] == evidence.get("declared_port"):
            info["capture_counterwitness"] = {
                "kind": "probe_numeric_port_matches_declared_container_port",
                "probe": key, "refs": sorted(b.positive),
                "limit": "declared_port_only_not_listener_or_attempt_bound"}
    if cause in evidence["mechanisms"]:
        m = Finding(b.positive)
    if cause in evidence["linked"]:
        l = Finding(b.positive)
    rivals = {rival: Finding(b.positive) for rival in evidence["linked"] if rival != cause}
    x = exclusion(CAUSES - {cause}, rivals)
    return finish()
