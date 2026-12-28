"""Shadow only. Distinguish an observed symptom from a displayed backend value."""
import re

from asrs_workload import recorded_endpoints_table, top_field
from cdea_address_comparison import template, SERVICE
from cdea_backend_routes import address
from cdea_candidate_sets import usable_refs
from cdea_log_roles import _records
from cdea_manifest_route import blocked, ENDPOINT_KINDS
from cdea_scoped_checks import ports, scoped_read
from observation_helpers import decode_log, named, resource_type, rows


def refused(raw, ns, peer):
    """One complete log field must bind both the destination and the failed dial."""
    for sample in _records(decode_log(raw)):
        if isinstance(sample, str):
            sample = decode_log(sample)
        if not isinstance(sample, dict) or sample.get("namespace", ns) != ns:
            continue
        error = sample.get("error")
        if isinstance(error, str) and re.search(
                rf"\bdial tcp {re.escape(peer)}: connect: connection refused\b", error):
            return True
    return False


def project(ledger, advice):
    """Return only references. Never modify a packet, close a cause or suppress a tool."""
    packet = advice.get("packet") or {}
    check = packet.get("check") or {}
    ns = ledger.namespace
    if (advice.get("reason") != "offer" or packet.get("goals") != ["service_impact"]
            or check.get("tool") != "GetResources"
            or check.get("arguments") != dict(namespace=ns, resource_type="endpoints")):
        return None
    keep = dict(status="open", refs=[])
    valid = usable_refs(ledger)
    basis = check.get("basis")
    refs = set(packet.get("refs", []))
    entries = {e["step"]: e for e in ledger.entries}
    if (blocked(ledger) or basis not in refs or not refs <= valid or len(entries) != len(ledger.entries)
            or any(type(i) is not int or not 0 < i < advice["request"] for i in entries)):
        return keep
    entry = entries[basis]
    args = entry["args"]
    name = args.get("name")
    if (entry["tool"] != "DescribeResource" or resource_type(args) != "deployments"
            or not name or args.get("namespace") != ns or not named(ledger.raw(basis), ns, name)):
        return keep

    def reads(tool, **criteria):
        return [e for e in ledger.entries if e["tool"] == tool and
                e["args"].get("namespace", ns) == ns and
                all(e["args"].get(k) == v for k, v in criteria.items())]

    # Use the existing same-namespace template contract, never a name match alone.
    manifests = reads("GetAppYAML", app_name=name)
    if len(manifests) != 1 or manifests[0]["step"] not in valid:
        return keep
    mr = manifests[0]["step"]
    parsed = template(ledger.raw(mr), ns, name)
    if not parsed:
        return keep
    selector, _ = parsed
    labels = {k+"="+v for k, v in selector.items()}
    if set((top_field(ledger.raw(basis), "Selector") or "").split(",")) != labels:
        return keep
    refs.add(mr)
    service = scoped_read(ledger, SERVICE, name)
    if service is False:
        return keep
    if service:
        sr, detail = service
        if set((top_field(detail, "Selector") or "").split(",")) != labels:
            return keep
        refs.add(sr)

    endpoints = [e for e in reads("GetResources", namespace=ns)
                 if resource_type(e["args"]) in ENDPOINT_KINDS and
                 e["args"].get("name") in (None, "", name)]
    if endpoints:
        # A scoped value can replace only that row, never the surrounding inventory.
        if len(endpoints) != 1 or endpoints[0]["step"] not in valid:
            return keep
        state, er, _ = recorded_endpoints_table(ledger, name)
        if state != "explicit_empty" or er != endpoints[0]["step"]:
            return keep
        if service and top_field(detail, "Endpoints") != "<none>":
            return keep
        return dict(status="empty_row", refs=sorted(refs | {er}))

    # A matching dial failure is symptom context. It cannot answer backend availability.
    tables = [e for e in reads("GetResources", namespace=ns) if resource_type(e["args"]) in SERVICE]
    if len(tables) != 1 or tables[0]["step"] not in valid:
        return keep
    tr = tables[0]["step"]
    if any(tables[0]["args"].get(k) for k in ("name", "label_selector", "field_selector", "limit")):
        return keep
    raw = ledger.raw(tr)
    table = rows(raw, ["NAME", "TYPE", "CLUSTER-IP", "EXTERNAL-IP", "PORT(S)"])
    scoped = ports(ledger).get(name)
    if not scoped or len(scoped[1]) != 1 or len(table) != len(raw.strip().splitlines())-1:
        return keep
    ip = address(table[name][2])
    if not ip or any(len(r) < 5 or (n != name and r[2] == ip) for n, r in table.items()):
        return keep
    peer = f"{ip}:{next(iter(scoped[1]))}"
    for e in reads("GetErrorLogs", namespace=ns):
        caller = e["args"].get("service_name")
        j = e["step"]
        if caller and caller != name and j in valid and refused(ledger.raw(j), ns, peer):
            return dict(status="symptom_only", refs=sorted(refs | {tr, j}))
    return keep
