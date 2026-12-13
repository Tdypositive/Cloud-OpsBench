"""Optional comparison of displayed configuration, without inferring Pod ownership."""
import re
from observation_helpers import RESOURCE_NAME, resource_type


def _labels(text):
    result = {}
    for pair in re.split(r"[,\s]+", text.strip()):
        match = re.fullmatch(r"([\w./-]+)=([\w.-]*)", pair, flags=re.ASCII)
        if not match or match[1] in result:
            return {}
        result[match[1]] = match[2]
    return result


def _field(text, key):
    values = [line[len(key)+1:].strip() for line in text.splitlines() if line.startswith(key+":")]
    return values[0] if len(values) == 1 else None


def _template(raw):
    # Require a complete label block ending at the next sibling field.
    lines = raw.splitlines()
    starts = [i for i,line in enumerate(lines) if line.rstrip() == "Pod Template:"]
    if len(starts) != 1:
        return {}
    values = []
    for line in lines[starts[0]+1:]:
        if not line.startswith("  "):
            return {}
        if re.match(r"^  \S[^:]*:", line):
            if line.startswith("  Labels:"):
                if values:
                    return {}
                values.append(line.partition(":")[2].strip())
            elif values:
                return _labels(" ".join(values))
        elif values:
            values.append(line.strip())
    return {}


def selector_context(ledger, recent, observed):
    """Only a fresh same-namespace comparison with a shared exact label.

    The same resource name nominates a comparison, never a binding. Suppress
    inconsistent snapshots and leave all actual Pod checks to the validators.
    """
    fresh = {a["ref"] for a in recent if a["ref"] in observed and a["tool"]=="DescribeResource"
             and a["effect"]["outcome"] not in {"unavailable","repeat"}}
    if not fresh:
        return []
    names = {}
    for entry in ledger.entries:
        args = entry["args"]
        if (entry["step"] not in observed or entry["tool"] != "DescribeResource"
                or args.get("namespace") != ledger.namespace):
            continue
        kind = resource_type(args)
        if kind in {"svc","service"}:
            kind = "services"
        name = args.get("name")
        if kind not in {"services","deployments"} or not isinstance(name,str) or not re.fullmatch(RESOURCE_NAME,name):
            continue
        names.setdefault(name,{}).setdefault(kind,[]).append(entry["step"])
    result = []
    for name, kinds in sorted(names.items()):
        if len(kinds)!=2 or not any(fresh.intersection(refs) for refs in kinds.values()):
            continue
        pair = {}
        for kind, refs in kinds.items():
            raw = ledger.raw(refs[-1])
            if (not isinstance(raw,str) or any(ledger.raw(r)!=raw for r in refs)
                    or _field(raw,"Name")!=name or _field(raw,"Namespace")!=ledger.namespace):
                break
            pair[kind] = raw
        if len(pair)!=2 or _field(pair["services"],"Endpoints") not in ("","<none>"):
            continue
        selector = _labels(_field(pair["services"],"Selector") or "")
        labels = _template(pair["deployments"])
        if not selector.items() & labels.items():
            continue
        different = sorted(k for k,v in selector.items() if labels.get(k)!=v)
        if different:
            result.append(dict(name=name, namespace=ledger.namespace,
                service_ref=kinds["services"][-1], template_ref=kinds["deployments"][-1],
                empty_endpoints=True, unmatched_template_keys=different[:5], omitted=len(different[5:])))
    return result
