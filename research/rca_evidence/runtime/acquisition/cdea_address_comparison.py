"""Compare two distinct service edges without ranking causes or executing tools."""
import re

import yaml

from cdea_backend_routes import endpoint_list
from cdea_manifest_route import _UniqueLoader
from cdea_scoped_checks import observed, ports, scoped_read, unique
from observation_helpers import field, named, resource_type, rows

HOST = r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?"
SERVICE = {"service", "services", "svc"}


def template(raw, ns, host):
    """One same-namespace Service selecting one Deployment template, not a live binding."""
    try:
        docs = [d for d in yaml.load_all(raw, Loader=_UniqueLoader) if d is not None]
        dep, = [d for d in docs if d["kind"] == "Deployment"]
        svc, = [d for d in docs if d["kind"] == "Service"]
        if any((d["metadata"]["namespace"], d["metadata"]["name"]) != (ns, host)
               for d in (dep, svc)):
            return None
        selector = svc["spec"]["selector"]
        labels = dep["spec"]["template"]["metadata"]["labels"]
        if (not isinstance(selector, dict) or not selector or not selector.items() <= labels.items()
                or not all(isinstance(k, str) and isinstance(v, str) for k, v in selector.items())
                or dep["spec"]["selector"] != {"matchLabels": selector}):
            return None
        spec = dep["spec"]["template"]["spec"]
        container, = spec["containers"]
        if spec.get("initContainers") or container.get("envFrom"):
            return None
        env = container["env"]
        if not isinstance(env, list) or len({e["name"] for e in env}) != len(env):
            return None
        addresses = []
        for e in env:
            if set(e) != {"name", "value"} or not isinstance(e["value"], str):
                continue
            m = re.fullmatch(rf"({HOST}):([1-9][0-9]{{0,4}})", e["value"])
            if (m and int(m[2]) <= 65535 and isinstance(e["name"], str)
                    and re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", e["name"])):
                addresses.append((e["name"], m[1], int(m[2])))
        return selector, addresses
    except (yaml.YAMLError, ValueError, KeyError, TypeError, AttributeError, RecursionError):
        return None


def backend(l, host, selector, key, target, refs):
    """A Pod observation is comparable only via a captured endpoint, never by name prefix."""
    svc = scoped_read(l, SERVICE, host)
    if svc is False:
        return "ambiguous"
    if svc:
        sr, raw = svc
        if set(field(raw, "Selector").split(",")) != {k+"="+v for k, v in selector.items()}:
            return "ambiguous"
        refs.add(sr)
    endpoint = unique(endpoint_list(field(svc[1], "Endpoints"))) if svc else None
    values = set()
    for j, args, pod in observed(l, "DescribeResource"):
        if resource_type(args) != "pods" or args.get("namespace") != l.namespace:
            continue
        obj = dict(l.facts("pod")).get(j, {})
        if not selector.items() <= (obj.get("labels") or {}).items():
            if endpoint and field(pod, "IP") == endpoint[0]:
                return "ambiguous"
            continue
        if (not svc or not named(pod, l.namespace, args.get("name"))
                or obj.get("status") != "Running" or not re.search(r"(?m)^\s*Ready\s+True\s*$", pod)
                or not endpoint or field(pod, "IP") != endpoint[0]
                or len(re.findall(r"(?m)^  [^ \n:]+:[ \t]*$", pod.partition("Containers:")[2].split("Conditions:")[0])) != 1
                or pod.count("    Environment:") != 1
                or re.search(r"(?m)^(Init Containers|Ephemeral Containers):", pod)):
            return "ambiguous"
        block = re.split(r"\n(?=\S| {1,5}\S)", pod.partition("    Environment:")[2], 1)[0]
        value = unique(re.findall(rf"(?m)^      {re.escape(key)}:[ \t]*(.*)$", block))
        m = re.fullmatch(rf"{re.escape(target)}:([1-9][0-9]{{0,4}})", (value or "").strip())
        if not m or int(m[1]) > 65535:
            return "ambiguous"
        refs.add(j)
        values.add(int(m[1]))
    return unique(values) if len(values) <= 1 else "ambiguous"


def compare(l, *, require_fresh=True):
    """Default to delivery on a contributing step. A state view can recheck all sources."""
    logs = [(j, a.get("service_name"), h)
            for tool in ("GetErrorLogs", "GetRecentLogs")
            for j, a, raw in observed(l, tool) if a.get("namespace") == l.namespace
            for h in re.findall(r"\blookup ([\w.-]+) [^\n]{0,120}no such host", raw)]
    edge = unique({(caller, h) for _, caller, h in logs if isinstance(caller, str)})
    if not edge or any(not re.fullmatch(HOST, n) for n in edge) or edge[0] == edge[1]:
        return None
    caller, host = edge
    manifests = [(j, raw) for j, a, raw in observed(l, "GetAppYAML") if a.get("app_name") == host]
    if not manifests or len({raw for _, raw in manifests}) != 1:
        return None
    mr, raw = manifests[0]
    parsed = template(raw, l.namespace, host)
    services = ports(l)
    if not parsed or not services.get(host):
        return None
    selector, addresses = parsed
    diff = unique((k, t, p) for k, t, p in addresses if t not in edge
                  and services.get(t) and p not in services[t][1])
    if not diff:
        return None
    key, target, port = diff
    sr, exposed = services[target]
    if len(exposed) != 1 or sum(t == target for _, t, _ in addresses) != 1:
        return None
    # Do not turn a partial, contradictory or differently scoped inventory into a negative.
    for _, a, table in observed(l, "GetResources"):
        if resource_type(a) not in SERVICE or a.get("namespace") != l.namespace:
            continue
        by_name = rows(table, ["NAME", "TYPE", "CLUSTER-IP", "EXTERNAL-IP", "PORT(S)"])
        if any(re.search(rf"(?m)^{re.escape(n)}\s", table) and
               (len(by_name) != len(table.strip().splitlines()) - 1 or len(by_name.get(n, [])) < 5
                or by_name[n][1] != "ClusterIP" or by_name[n][2] == "None"
                or a.get("name") not in (None, "", n)) for n in (host, target)):
            return None
    refs = {min(j for j, c, h in logs if (c, h) == edge), mr, sr, services[host][0]}
    for j, a, raw in observed(l, "GetServiceDependencies"):
        if a.get("service_name") == host:
            tail = raw.partition("[Downstream (Calls)]:")[2]
            if not re.search(rf"(?m)^[├└]── {re.escape(target)}[ \t]*$", tail):
                return None
            refs.add(j)
    target_detail = scoped_read(l, SERVICE, target)
    if target_detail is False:
        return None
    if target_detail:
        tr, body = target_detail
        live_ports = re.findall(r"(?m)^Port:[^\n]*?([0-9]+)/TCP[ \t]*$", body)
        if (len(re.findall(r"(?m)^Port:", body)) != 1
                or live_ports != [str(next(iter(exposed)))]):
            return None
        refs.add(tr)
    actual = backend(l, host, selector, key, target, refs)
    if actual == "ambiguous" or (require_fresh and l.entries[-1]["step"] not in refs):
        return None
    result = dict(refs=sorted(refs), lookup_failed=[caller, host], template_edge=[host, target],
                  template_port=port, service_tcp_port=next(iter(exposed)),
                  limit="Different hops. This port difference alone cannot explain the lookup failure. "
                        "Verify dependency and actual client use before attribution.")
    if actual is not None:
        result["endpoint_pod_env_port"] = actual
        if actual != port:
            result["limit"] = ("Pod and template differ. Do not infer a live defect from the template. "
                               "The lookup failure is on a separate hop.")
    return result
