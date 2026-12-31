"""Stage 130. Read-only timing audit. No suggestions, tool execution, model calls or scoring."""
from collections import Counter
from hashlib import sha256
import ipaddress
import json
from pathlib import Path
import re
from tempfile import TemporaryDirectory
from traceback import extract_tb
from types import SimpleNamespace as NS

import coverage129 as prior
import object128 as objects
import use127 as u

require = u.require
HOST = r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?"
IP = r"(?:\d{1,3}(?:\.\d{1,3}){3}|\[IP-\d+\])"
LOG = {"GetErrorLogs", "GetRecentLogs"}


def address(ip):
    if re.fullmatch(r"\[IP-\d+\]", ip):
        return True  # Consistent redaction token only within a single 119 trajectory.
    try:
        return str(ipaddress.IPv4Address(ip)) == ip
    except ValueError:
        return False


def labels(raw):
    parts = raw.split(",")
    if not all(re.fullmatch(r"[\w./-]+=[\w.-]+", p) for p in parts):
        return None
    pairs = dict(p.split("=") for p in parts)
    return pairs if len(pairs) == len(parts) else None


def table(raw, header):
    rows = [line.split() for line in raw.splitlines() if line.strip()]
    if not rows or rows[0][:len(header)] != header:
        return []
    if any(len(r) < len(header) for r in rows[1:]) or len({r[0] for r in rows[1:]}) != len(rows)-1:
        return []
    return rows[1:]


def services(x, ns):
    raw, name = x.observation, x.action_input.get("name")
    if x.action_name == "GetResources":
        header = "NAME TYPE CLUSTER-IP EXTERNAL-IP PORT(S) AGE".split()
        wide = raw.splitlines()[0].split() == header + ["SELECTOR"]
        for r in table(raw, header):
            if not name or r[0] == name:
                yield r[0], r[2], r[4], r[6] if wide and len(r) == 7 else "", None
    elif x.action_name == "DescribeResource" and name and objects.classify(raw, name, ns) == "detail":
        ports = re.findall(r"^Port:[ \t]+(?:\S+[ \t]+)?(\d+/TCP)[ \t]*$", raw, re.M)
        ep = re.findall(r"^Endpoints:[ \t]*(.*)$", raw, re.M)
        yield (name, objects.field(raw, "IP") or "", ",".join(ports),
               objects.field(raw, "Selector") or "", ep[0].strip() if len(ep) == 1 else None)


def pod_state(x):
    raw = x.observation
    header = "NAME READY STATUS RESTARTS AGE".split()
    cols = raw.splitlines()[0].split()
    for r in table(raw, header):
        ip = r[5] if cols[5:6] == ["IP"] and len(r) > 5 and address(r[5]) else None
        meta = labels(r[-1]) if cols[-1] == "LABELS" else None
        ready = re.fullmatch(r"(\d+)/(\d+)", r[1])
        if ready:
            yield r[0], ip, meta, r[2] == "Running" and int(ready[1]) > 0 and ready[1] == ready[2]


def evidence(history, prompt, ns):
    """Only earlier visible native observations. No gold labels, answers or packet content."""
    signals, catalog, pods, failed_probes = {}, [], [], []
    for x in history:
        a, raw, ref = x.action_input, x.observation, x.step_id
        if (not raw or x.error or a.get("namespace") != ns or not prior.visible(prompt, x)):
            continue
        if x.action_name == "CheckServiceConnectivity" and raw.strip().lower() == "connection failed":
            failed_probes.append(ref)  # no positive source or workload binding from this text
        if x.status != "observed":
            continue
        kind = a.get("resource_type")
        if x.action_name in LOG:
            for ip, port in re.findall(rf"\bdial tcp ({IP}):([1-9]\d{{0,4}}): connect: connection refused\b", raw):
                if address(ip) and int(port) <= 65535:
                    signals.setdefault(("tcp", ip, port), ref)
            for host in re.findall(rf"\blookup ({HOST}) on {IP}:53: no such host\b", raw):
                signals.setdefault(("dns", host, None), ref)
        elif kind in ("service", "services", "svc"):
            catalog.extend((ref, *s) for s in services(x, ns))
        elif (x.action_name == "GetResources" and kind in ("pod", "pods") and not a.get("name")
              and not any(a.get(k) for k in ("label_selector", "field_selector", "limit"))):
            pods.extend((ref, *p) for p in pod_state(x))
        elif (x.action_name == "DescribeResource" and kind in ("pod", "pods") and a.get("name")
              and objects.classify(raw, a["name"], ns) == "detail"):
            ip = objects.field(raw, "IP")
            ready = re.findall(r"^  Ready[ \t]+(True|False)[ \t]*$", raw, re.M)
            status = objects.field(raw, "Status")
            if ip and address(ip) and len(ready) == 1 and status:
                pods.append((ref, a["name"], ip, None, status == "Running" and ready == ["True"]))

    out = dict(signal="none", service=None, refs=[], support="unknown", probes=list(failed_probes))
    if len(signals) != 1:
        if signals:
            out.update(signal="multiple", refs=sorted(set(signals.values())))
        return out
    (kind, value, port), log_ref = next(iter(signals.items()))
    out.update(signal=kind, refs=[log_ref])
    # A DNS lookup identifies a queried name, not a successful resolution.
    hits = [r for r in catalog if (r[1] == value if kind == "dns" else
                                   r[2] == value and f"{port}/TCP" in r[3].split(","))]
    if len({r[1] for r in hits}) != 1:
        return out
    name = hits[0][1]
    related = [r for r in catalog if r[1] == name]
    if len({r[2] for r in related if address(r[2])}) > 1:
        return out
    out.update(service=name, refs=sorted({log_ref, *(r[0] for r in related)}))
    selectors = {s for _, _, _, _, s, _ in related if s and s != "<none>"}
    ends = {ep for *_, ep in related if ep is not None}
    if len(selectors) > 1 or len(ends) > 1:
        out["support"] = "conflict"
        return out
    sel = labels(next(iter(selectors))) if selectors else None
    keyed = [(ref, pod, ready) for ref, pod, _, meta, ready in pods
             if sel and meta and sel.items() <= meta.items()]
    if sel and any(p[3] for p in pods):
        out["refs"] = sorted(set(out["refs"]) | {p[0] for p in pods if p[3]})
        out["support"] = "selector_candidate" if keyed else "no_visible_label_match"
    if not ends:
        return out
    endpoint = next(iter(ends))
    if endpoint in ("", "<none>"):
        out["support"] = "empty_endpoints"
        return out
    m = re.fullmatch(rf"({IP}):([1-9]\d{{0,4}})", endpoint)
    if not m or not address(m[1]) or int(m[2]) > 65535:
        out["support"] = "endpoint_unresolved"
        return out
    match = [(ref, pod, ready) for ref, pod, ip, _, ready in pods if ip == m[1]]
    if len({pod for _, pod, _ in match}) != 1:
        out["support"] = "endpoint_unresolved"
        return out
    linked = match[0][1]
    states = {r[4] for r in pods if r[1] == linked}
    mismatch = any((ip and ip != m[1]) or (sel and meta and not sel.items() <= meta.items())
                   for _, pod, ip, meta, _ in pods if pod == linked)
    out["refs"] = sorted(set(out["refs"]) | {r[0] for r in pods if r[1] == linked})
    if mismatch or len(states) != 1:
        out["support"] = "conflict"
    else:
        out["support"] = "endpoint_running_ready" if True in states else "endpoint_not_ready"
    return out


def scan(seq, prompts, visits, statuses=None):
    history, frames = [], []
    start = visits[0] if visits else None
    for n, (s, prompt) in enumerate(zip(seq, prompts, strict=True), 1):
        require(n == s["step_id"], "step order")
        if start and n >= start:
            frame = evidence(history, prompt, history[0].action_input["namespace"])
            require(all(ref < n for ref in frame["refs"] + frame["probes"]), "future receipt")
            frames.append(dict(request=n, **frame))
        if s["action_type"] == "tool":
            status = (statuses[n] if statuses is not None else
                      u.audit.status(s["action_name"], s["action_input"], s["observation"], s["error"]))
            history.append(prior.event(NS(**s), status))
    return frames


def summarize(frames, claim=None):
    anchor = frames[0]["request"]
    require(not frames[0]["service"] and frames[0]["signal"] == "none", "earlier target")
    later = frames[1:]
    weak = [f for f in later if f["signal"] in ("tcp", "dns")]
    hits = [f for f in later if f["service"]]
    ready = [f for f in hits if f["support"].startswith("endpoint_") and f["support"] != "endpoint_unresolved"]
    transitions = []
    last = None
    for f in frames:
        signature = (f["signal"], f["service"], f["support"], f["probes"])
        if signature != last:
            transitions.append({k: v for k, v in f.items() if k != "service"} | {"identified": bool(f["service"])})
        last = signature
    out = dict(coverage=anchor, first_signal=weak[0]["request"] if weak else None,
               first_service=hits[0]["request"] if hits else None,
               first_endpoint_state=ready[0]["request"] if ready else None,
               eligible_requests=len(hits), transitions=transitions)
    if claim:
        n, term = claim
        now, = [f for f in frames if f["request"] == n]
        aligned = [f for f in hits if f["request"] <= n]
        out.update(claim=n, at_claim=now["support"], signal_at_claim=now["signal"],
                   probe_before_claim=bool(now["probes"]),
                   same_term=aligned[0]["service"] == term if aligned else None,
                   identified_at_claim=now["service"] == term,
                   alert_lead=n-aligned[0]["request"] if aligned else None)
    return out


def historical(tmp, known):
    # Use the stage 129 inclusion criteria on all histories; only the saved visit schedule
    # determines where the timing comparison is enabled.
    u.restore(tmp, include=lambda p: p.name in {"trace.json", "model.jsonl", "result.json",
                                                "summary.json", "advice.json", "routing.json"})
    builders, cases, counts, rows = u.context(), set(), Counter(), []
    targets = {r["trace"]: r["visits"] for r in known["coverage"]}
    with (u.STUDY/"exposure_inventory.csv").open(encoding="utf8") as f:
        allowed = {r["id"] for r in u.csv.DictReader(f) if r["system"] == "boutique" and r["role"] == "development"}
    for p in sorted(tmp.rglob("trace.json")):
        v = u.read(p)
        seq = v.get("steps") or []
        if not seq:
            continue
        journal = u.logs(p.with_name("model.jsonl"))
        links = u.align(seq, journal)
        if not links or not all(journal[j]["model"] == "qwen3.8-flash" for j in links):
            continue
        if "boutique_scheduling_lab" in str(p) or not (p.with_name("result.json").exists()
                                                       or (p.parent.parent/"summary.json").exists()):
            continue
        try:
            rendered = list(u.reconstruct(p, v, builders))
        except IndexError as exc:
            require(any(f.name == "quota_note" for f in extract_tb(exc.__traceback__)), "unexpected route")
            continue
        if not all(rendered):
            continue
        cid = u.case(p)
        require(v["system_name"] == "boutique" and sha256(cid.encode()).hexdigest()[:20] in allowed, "scope")
        key = sha256(p.read_bytes()).hexdigest()[:9]
        visits = [e["step"] for e in targets.get(key, [])]
        require(len(visits) <= 1, "new visit schedule")
        frames = scan(seq, [r[1] for r in rendered], visits)
        counts["traces"] += 1
        counts["requests"] += len(seq)
        cases.add(cid)
        if not visits:
            require(not frames, "silent path")
            counts["silent_traces"] += 1
            continue
        rows.append(dict(trace=key, case=cid, **summarize(frames, u.CLAIMS.get(key))))
    counts["cases"] = len(cases)
    require(all(known["counts"][k] == counts[k] for k in ("traces", "requests", "cases")), "sample")
    require(len(rows) == len(targets) and {r["trace"] for r in rows} == set(targets), "projection drift")
    return dict(counts=counts, rows=rows)


def recorded(rows):
    counts, report = Counter(), []
    for t in rows:
        visits = [e["request"] for e in t.get("advice", []) if prior.target(e["packet"])]
        statuses = {e["step"]: e["receipt"] for e in t.get("gap", [])}
        frames = scan(t["steps"], [s["prompt"] for s in t["steps"]], visits,
                      statuses if t["arm"] == "native_cdea" else None)
        counts["traces"] += 1
        counts["requests"] += len(t["steps"])
        if not visits:
            require(not frames, "unexpected 119 event")
            counts["silent_traces"] += 1
            continue
        claim = None
        if t["case"].split("/")[1] == "admission":
            # Stage 129 annotation for evaluation only, after the last prefix is processed.
            claim = (7, t["steps"][6]["action_input"]["name"])
        view = summarize(frames, claim)
        position = view["first_service"]
        if position:
            s = t["steps"][position-1]
            view["original_action"] = s["action_name"]
            view["original_new_milestones"] = s["score"]["add"]
            view["other_packet"] = prior.MARKER in s["prompt"]
        report.append(dict(case=t["case"], repeat=t["round"], **view))
    require(counts["requests"] == 161 and len(report) == 3, "119 population")
    return dict(counts=counts, rows=report)


def totals(rows):
    flagged = [r for r in rows if r.get("claim")]
    hits = [r for r in rows if r["first_service"]]
    return dict(coverage_traces=len(rows), signal=sum(bool(r["first_signal"]) for r in rows),
                identified=len(hits), distinct_cases=len({r["case"] for r in hits}),
                repeated_if_every_turn=sum(r["eligible_requests"]-1 for r in hits),
                first_service_support=Counter(next(f["support"] for f in r["transitions"]
                                                   if f["request"] == r["first_service"]) for r in hits),
                annotated=len(flagged), same_term=sum(r["same_term"] is True for r in flagged),
                wrong_term=sum(r["same_term"] is False for r in flagged),
                missed=sum(r["same_term"] is None for r in flagged),
                earlier=sum((r["alert_lead"] or 0) > 0 for r in flagged),
                same_request=sum(r["alert_lead"] == 0 for r in flagged),
                endpoint_state_by_claim=sum(bool(r["first_endpoint_state"] and
                                                  r["first_endpoint_state"] <= r["claim"]) for r in flagged))


def controls(rows):
    """Perturb 119 prefixes in memory. Do not substitute evidence in the recorded comparison."""
    tests = {}
    a, = [r for r in rows if r["arm"] == "native_cdea" and r["round"] == 1 and "admission" in r["case"]]
    b, = [r for r in rows if r["arm"] == "native_cdea" and r["round"] == 2 and "/service/" in r["case"]]

    def check(label, tr, n, want, identified=True, drop=(), edit=None, hide=None):
        prefix = tr["steps"][:n-1]
        prompt = tr["steps"][n-1]["prompt"]
        statuses = {e["step"]: e["receipt"] for e in tr["gap"]}
        history = []
        for s in prefix:
            ref = s["step_id"]
            if s["action_type"] != "tool" or ref in drop:
                continue
            x = prior.event(NS(**s), statuses[ref])
            x.action_input = dict(x.action_input)
            if edit and ref == edit[0]:
                before = x.observation
                edit[1](x)
                require(before != x.observation and before in prompt, "unused perturbation")
                prompt = prompt.replace(before, x.observation)
            if ref == hide:
                prompt = prompt.replace(x.observation, "unavailable")
            history.append(x)
        state = evidence(history, prompt, prefix[0]["action_input"]["namespace"])
        require(state["support"] == want and bool(state["service"]) == identified, label)
        tests[label] = [identified, want]

    def mutate(old, new):
        return lambda x: setattr(x, "observation", x.observation.replace(old, new))

    endpoint = objects.field(b["steps"][4]["observation"], "Endpoints")
    service = b["steps"][4]["action_input"]["name"]
    namespace = b["steps"][4]["action_input"]["namespace"]
    port = re.search(rf"dial tcp {IP}:(\d+):", a["steps"][5]["observation"])[1]
    check("no_matching_row", a, 7, "no_visible_label_match")
    check("no_log", a, 7, "unknown", False, drop=(6,))
    check("no_service_catalog", a, 7, "unknown", False, drop=(3,))
    check("hidden_log", a, 7, "unknown", False, hide=6)
    check("no_labels", a, 7, "unknown", drop=(4,))
    check("empty_not_absence", a, 8, "empty_endpoints")
    check("original_correction", a, 9, "empty_endpoints")
    check("dns_name_only", b, 5, "unknown", False, drop=(3,))
    check("ready_endpoint", b, 6, "endpoint_running_ready")
    check("missing_pod_table", b, 6, "endpoint_unresolved", drop=(1,))
    check("service_without_endpoint_detail", b, 6, "unknown", drop=(5,))
    check("running_not_ready", b, 6, "endpoint_not_ready", edit=(1, mutate("1/1", "0/1")))
    check("pod_name_irrelevant", b, 6, "endpoint_running_ready",
          edit=(1, mutate(service + "-", "unrelated-")))
    check("missing_endpoint", b, 6, "endpoint_unresolved",
          edit=(5, mutate(endpoint, "[IP-99999]:1234")))
    check("wrong_port", a, 7, "unknown", False, edit=(6, mutate(f":{port}:", ":65534:")))
    check("different_scope", b, 6, "unknown", edit=(5, mutate(namespace, "elsewhere")))
    check("mixed_signal", a, 7, "unknown", False,
          edit=(6, lambda x: setattr(x, "observation", x.observation + "\nlookup other on [IP-1]:53: no such host")))
    # A label match is still only a candidate. A known endpoint with two Pod identities is ambiguous.
    sel = objects.field(a["steps"][6]["observation"], "Selector")
    first_label = a["steps"][3]["observation"].splitlines()[1].split()[-1].split(",")[0]
    check("selector_candidate_is_not_an_endpoint", a, 7, "selector_candidate",
          edit=(4, mutate(first_label, sel)))
    def duplicate_ip(x):
        first = x.observation.splitlines()[0]
        row = next(r for r in x.observation.splitlines()[1:] if endpoint.split(":")[0] in r.split())
        x.observation += "\nalternative " + " ".join(row.split()[1:]) + "\n"
        require(first.startswith("NAME"), "fixture header")
    check("ambiguous_pod_ip", b, 6, "endpoint_unresolved", edit=(1, duplicate_ip))
    return tests


def run(tmp):
    known = u.read(u.audit.RESULTS/"COVERAGE129.json")
    old = historical(tmp, known["projected"])
    live = recorded(u.audit.records())
    for group in (old, live):
        group["summary"] = totals(group["rows"])
    require(old["summary"]["annotated"] == 11 and live["summary"]["annotated"] == 1, "annotation loss")
    return dict(historical=old, recorded=live, controls=controls(u.audit.records()))


if __name__ == "__main__":
    with TemporaryDirectory() as temp:
        print(json.dumps(run(Path(temp)), sort_keys=True, ensure_ascii=False, indent=2))
