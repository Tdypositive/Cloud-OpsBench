"""Local probe failure verification from one active, bound container.

Do not infer a listener is absent from a declared port, an incorrect timing
configuration from a short interval, or a too-low limit from an OOM hint.
L concerns the captured probe failure and restart/readiness effect only.
"""
import re
import ipaddress

from asrs_decision import Candidate, Finding
from asrs_competitors import exclusion
from asrs_workload import bound_pod, app_pods, top_field, ready_pod
from asrs_scheduling import observed_rows, quantity, check
from observation_helpers import named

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
    port_effects = []
    refused_effects = []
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
        target_failures = [bool(re.search(r'(?:service "|dial tcp |http://)' + addr + r'(?=["/ :])', msg)
                             and re.search(r"timeout|connection refused|deadline exceeded", msg, re.I))
                             for msg in messages]
        if config[0] == peer[0] and config[1] != port and peer[1] == port and any(target_failures):
            mechanisms.add(port_cause)
            # Liveness can be independently corroborated by an observed
            # working readiness endpoint at the same bound Pod. Readiness
            # failures do not establish that the liveness peer succeeded.
            if (kind == "Liveness" and effect and all(target_failures)
                    and peer[0] == "grpc" and ready_pod(raw)):
                port_effects.append({"cause":port_cause,"failed_port":config[1],
                                     "working_candidate_port":peer[1],"pod_ip":ip})
                # A positive, explicit TCP refusal is stronger than timeout.
                # Require every recorded failure of this probe to name the
                # exact wrong endpoint and explicitly report refusal.
                refused = all(re.search(r"(?i)\bconnection refused\b", msg)
                              and re.search(r'dial tcp ' + addr + r'(?=[:\s])', msg)
                              for msg in messages)
                container_ready = one(body, r"^[ \t]+Ready:[ \t]*(True|False)[ \t]*$") == "True"
                other_failures = any("Readiness probe failed:" in line for line in events)
                oom = bool(re.search(r"(?m)^\s*Reason:\s*OOMKilled\s*$", raw))
                if refused and container_ready and not other_failures and not oom:
                    refused_effects.append({"cause": port_cause, "failed_port": config[1],
                                            "ready_peer_port": peer[1], "pod_ip": ip})
    info.update(mechanisms=sorted(mechanisms), linked=sorted(linked),
                declared_port=port, liveness=list(live), readiness=list(ready),
                restart_count=int(restart) if restart is not None else None,
                liveness_killing_observed=killed, captured_not_ready=not_ready,
                port_effect_candidates=port_effects, observable_refused_effects=refused_effects)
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


def corroborate_liveness_port(ledger, app, binding, evidence, info):
    effects = evidence.get("port_effect_candidates", [])
    if len(effects) != 1 or effects[0]["cause"] != LIVE_PORT:
        return frozenset()
    effect = effects[0]
    port, ip = effect["working_candidate_port"], effect["pod_ip"]
    # The native cache may return Connection failed even for a missing key.
    # Only a positive address-bound observation can corroborate the peer.
    matching = [(e, step.observation) for e, step in zip(ledger.entries, ledger.steps, strict=True)
                if e["tool"] == "CheckServiceConnectivity"
                and e["args"].get("namespace") == ledger.namespace
                and e["args"].get("service_name") == app and e["args"].get("port") == port]
    expected = re.compile(re.escape(app) + r" \(" + re.escape(ip) + ":" + str(port)
                          + r"\) open\s+Connection Succeeded\s*")
    if matching and all(e["status"] == "observed" and isinstance(raw,str)
                        and expected.fullmatch(raw.strip()) for e,raw in matching):
        refs = frozenset(e["step"] for e,_ in matching) | binding.positive
        info["port_effect_corroboration"] = dict(effect, refs=sorted(refs),
            scope="captured_ready_peer_endpoint_and_liveness_restart",
            limits=["not_listener_inventory","not_same_probe_attempt","timing_counterfactual_unverified"])
        return refs
    if not matching:
        for e, raw in observed_rows(ledger):
            if e["step"] in binding.positive and named(raw, ledger.namespace, app):
                info["next_checks"] = [check("CheckServiceConnectivity",
                    {"namespace":ledger.namespace,"service_name":app,"port":port},e["step"],
                    "The ready peer endpoint is independently observed open at the bound Pod IP.",
                    "The observation does not corroborate the bound peer endpoint.")]
                info["read_goal_kind"] = "local_link_test"
                info["next_check_obligations"] = ["L"]
                break
    return frozenset()


def runtime_conditions(ledger, proposal, *, observable=False):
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
        if not names:
            from asrs_workload import discover_pod_checks
            discover_pod_checks(ledger, app, info)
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
    linked = {key: b.positive for key in evidence["linked"]}
    if LIVE_PORT in evidence["mechanisms"]:
        context = info if cause == LIVE_PORT else {}
        if (refs := corroborate_liveness_port(ledger, app, b, evidence, context)):
            linked[LIVE_PORT] = refs
    if observable and cause == LIVE_PORT and cause not in linked:
        alternatives = evidence.get("observable_refused_effects", [])
        # Do not override an explicit contradictory or unavailable peer
        # response: this alternative is for an unrequested source only.
        peer = alternatives[0] if len(alternatives) == 1 else None
        attempted_peer = peer and any(e["tool"] == "CheckServiceConnectivity"
            and e["args"].get("namespace") == ledger.namespace
            and e["args"].get("service_name") == app
            and e["args"].get("port") == peer["ready_peer_port"] for e in ledger.entries)
        if peer and not attempted_peer:
            linked[cause] = b.positive
            info["observable_linkage"] = dict(peer, refs=sorted(b.positive),
                predicate="bound_wrong_endpoint_refusal_ready_peer_and_liveness_restart",
                limits=["captured_local_effect_only","not_complete_listener_inventory",
                        "not_same_attempt_counterfactual"])
            info["next_checks"] = []
            info["next_check_obligations"] = []
    if cause in linked:
        l = Finding(linked[cause])
        probe_discrimination(cause, b, l, evidence, pod, info)
    rivals = {rival: Finding(refs) for rival, refs in linked.items() if rival != cause}
    x = exclusion(CAUSES - {cause}, rivals)
    return finish()


def probe_discrimination(cause, binding, linkage, evidence, pod, info):
    """Distinguish numeric target vs protocol predicates of one liveness probe.

    Require a currently Ready container with a gRPC readiness peer at its
    declared port and a bound liveness-triggered restart. Port diagnosis also
    requires positive same-Pod connectivity from a separate admitted read.
    Timing, memory and readiness failures remain outside this finite domain.
    A malformed HTTP response is not proof of all listener behavior.
    """
    if cause not in {LIVE_PROTOCOL, LIVE_PORT} or not ready_pod(pod):
        return
    body = re.search(r"(?ms)^Containers:[ \t]*\r?\n(.*?)(?=^[^ \t\r\n][^\r\n]*:|\Z)", pod)
    if not body or one(body[1], r"^[ \t]+Ready:[ \t]*(True|False)[ \t]*$") != "True":
        return
    if set(evidence.get("mechanisms", ())) != {cause}:
        return
    if any(re.search(r"\bReadiness probe failed:", line)
           for line in pod.splitlines() if re.match(r"\s*Warning\s+Unhealthy\s+", line)):
        return
    if re.search(r"(?m)^\s*Reason:\s*OOMKilled\s*$", pod):
        return
    port = evidence.get("declared_port")
    live, ready = evidence.get("liveness"), evidence.get("readiness")
    if not port or ready != ["grpc", port] or not evidence.get("liveness_killing_observed") or not evidence.get("restart_count"):
        return
    refs = binding.positive | linkage.positive
    if cause == LIVE_PROTOCOL and live == ["http", port] and cause in evidence.get("linked", ()):
        rival, predicate = LIVE_PORT, "liveness_numeric_target_matches_ready_peer"
    elif (cause == LIVE_PORT and live and live[0] == "grpc" and live[1] != port
          and set(info.get("port_effect_corroboration", {}).get("refs", ())) == refs
          and linkage.positive - binding.positive):
        rival, predicate = LIVE_PROTOCOL, "liveness_protocol_matches_ready_peer"
    else:
        return
    info["probe_discrimination"] = {"domain": "captured_liveness_peer_configuration_predicates",
        "lead": cause, "peer_ready": True, "refs": sorted(refs),
        "rival": rival, "predicate": predicate}
    info["bounded_discrimination"] = {
        "domain": "captured_liveness_peer_configuration_predicates",
        "coverage_refs": sorted(refs),
        "rival_counterwitnesses": {rival: {"predicate": predicate, "refs": sorted(binding.positive)}},
        "outside_domain_causes": sorted(CAUSES - {cause, rival}),
        "limits": ["captured_same_container_probe_configuration_and_restart",
                   "not_listener_inventory_or_same_attempt",
                   "timing_memory_and_readiness_mechanisms_not_excluded"]}
