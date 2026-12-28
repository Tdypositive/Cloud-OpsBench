"""Offline alternatives to phase 80 suggestions. Never infer ownership from a service name."""
import re

from asrs_workload import top_field
from cdea_actions import select_check
from cdea_backend_routes import endpoint_list
from cdea_candidate_sets import usable_refs
from cdea_selector_context import _labels, _template
from observation_helpers import RESOURCE_NAME, resource_type


def equivalent(rows, entries):
    """Replace step references with the exact same observed action and receipt."""
    mapped = {e["step"]:(e["tool"], e["args"], e["observation_sha256"])
              for e in entries if e["status"]=="observed" and not e.get("error")}
    out = []
    for row in rows:
        check = row["check"]
        if check["basis"] not in mapped or not set(row["refs"]) <= mapped.keys():
            return None
        out.append(dict(row,refs=[mapped[r] for r in row["refs"]],
                        check=dict(check,basis=mapped[check["basis"]])))
    return out


def repeated(entries, records):
    """Only the immediately preceding identical tool result, possibly across one carry."""
    if len(entries)<2 or len(records)<2 or records[-1]["reason"]!="offer":
        return False
    i = -3 if records[-2]["reason"]=="carry" else -2
    if len(records)<-i or records[i]["reason"]!="offer":
        return False
    a,b = entries[-2:]
    if (records[i]["request"]!=a["step"]+1 or records[-1]["request"]!=b["step"]+1
            or any(e.get("error") or e["status"]!="observed" for e in (a,b))
            or any(a[k]!=b[k] for k in ("tool","args","observation_sha256"))):
        return False
    old = equivalent(records[i]["frontier"],entries[:-1])
    return bool(old and old == equivalent(records[-1]["frontier"],entries))


def endpoints(raw):
    lines = raw.strip().splitlines()
    if not lines or lines[0].split()!=["NAME","ENDPOINTS","AGE"]:
        return None
    table = {}
    for line in lines[1:]:
        row = line.split()
        if (len(row)!=3 or not re.fullmatch(RESOURCE_NAME,row[0]) or row[0] in table
                or not re.fullmatch(r"(?:\d+[smhdy])+",row[2])
                or (row[1]!="<none>" and not endpoint_list(row[1]))):
            return None
        table[row[0]] = "empty" if row[1]=="<none>" else "populated"
    return table or None


def selectors(raw):
    lines = raw.strip().splitlines()
    if not lines or lines[0].split()!=["NAME","TYPE","CLUSTER-IP","EXTERNAL-IP","PORT(S)","AGE","SELECTOR"]:
        return None
    result = {}
    for line in lines[1:]:
        row = line.split()
        if (len(row)!=7 or not re.fullmatch(RESOURCE_NAME,row[0]) or row[0] in result
                or not re.fullmatch(r"(?:\d+[smhdy])+",row[5])):
            return None
        result[row[0]] = _labels(row[-1]) if row[1] in {"NodePort","ClusterIP","LoadBalancer"} else {}
    return result or None


def matches(labels, selector):
    return bool(labels and selector and selector.items() <= labels.items())


def detail(raw, ns, name):
    if (top_field(raw,"Name")!=name or top_field(raw,"Namespace")!=ns
            or top_field(raw,"Type") not in {"NodePort","ClusterIP","LoadBalancer"}):
        return None
    selector = _labels(top_field(raw,"Selector") or "")
    value = top_field(raw,"Endpoints")
    if not selector or value is None:
        return None
    if value in ("","<none>"):
        return selector, "blank" if not value else "empty"
    return (selector,"populated") if endpoint_list(value) else None


def target(ledger, check):
    basis = check["basis"]
    entry, = [e for e in ledger.entries if e["step"]==basis]
    args = entry["args"]
    name = args.get("name")
    raw = ledger.raw(basis)
    if (basis not in usable_refs(ledger) or entry["tool"]!="DescribeResource"
            or resource_type(args)!="deployments" or args.get("namespace")!=ledger.namespace
            or not name or top_field(raw,"Name")!=name or top_field(raw,"Namespace")!=ledger.namespace):
        return None
    labels = _template(raw)
    return (name,labels) if labels else None


def evidence(ledger, labels):
    """Display context only. A blank detail and an explicit empty table stay separate."""
    valid = usable_refs(ledger)
    statuses, by_name, tables = {}, {}, []
    attempted = set()
    wide = False
    def put(store, name, value):
        if store is statuses and {store.get(name),value}=={"blank","empty"}:
            store[name] = "empty"
        elif name in store and store[name]!=value:
            store[name] = None
        else:
            store[name] = value

    for e in ledger.entries:
        a = e["args"]
        if a.get("namespace")!=ledger.namespace:
            continue
        kind = resource_type(a)
        name = a.get("name")
        service = kind in {"svc","services","service"}
        is_wide = (e["tool"]=="GetResources" and service and a.get("output_wide") is True
                   and not name and not any(a.get(k) for k in ("show_labels","label_selector","output_yaml")))
        wide |= is_wide
        if e["tool"]=="DescribeResource" and service:
            attempted.add(name)
        if e["step"] not in valid:
            continue
        raw = ledger.raw(e["step"])
        if is_wide:
            for key,value in (selectors(raw) or {}).items():
                put(by_name,key,value)
        elif e["tool"]=="DescribeResource" and service and name:
            data = detail(raw,ledger.namespace,name)
            if data:
                put(by_name,name,data[0])
                put(statuses,name,data[1])
        elif (e["tool"]=="GetResources" and kind in {"ep","endpoints","endpoint"}
              and not any(a.get(k) for k in ("show_labels","label_selector","output_yaml","output_wide"))):
            table = endpoints(raw)
            if not table or (name and set(table)!={name}):
                continue
            tables.append(e["step"])
            for key,value in table.items():
                put(statuses,key,value)
    eligible = {k for k,sel in by_name.items() if matches(labels,sel)}
    empty = {k for k,v in statuses.items() if v=="empty"}
    return dict(attempted=attempted,wide=wide,eligible=eligible,empty=empty,
                blank={k for k,v in statuses.items() if v=="blank"},tables=tables,
                paired=eligible & empty, unresolved=empty-by_name.keys())


def proposal(ledger, registry, check, mode, *, after_list=False):
    """Decide before reading any alternative. Baseline and non-service actions are unchanged."""
    if mode not in ("baseline","named","coverage","reuse"):
        raise ValueError("Unknown strategy")
    default = None if after_list else check
    if (mode=="baseline" or check["tool"]!="GetResources" or
            check["arguments"]!={"namespace":ledger.namespace,"resource_type":"endpoints"} or
            not (scope:=target(ledger,check))):
        return default
    name,labels = scope
    facts = evidence(ledger,labels)
    if mode=="reuse" and not after_list:
        # Exchange one offer only when an explicit, same-name empty row is
        # already visible. The name merely nominates a row for comparison.
        if name in facts["empty"] and name in facts["unresolved"]:
            return proposal(ledger, registry, check, mode, after_list=True) or check
        return check
    if mode=="named" and not after_list:
        # Deliberately weak comparator. A same-name read is only an exploratory hypothesis.
        if name in facts["eligible"] & (facts["blank"] | facts["empty"]):
            return None
        if name in facts["attempted"]:
            return check
        wire = dict(tool="DescribeResource",arguments=dict(resource_type="services",
                    namespace=ledger.namespace,name=name),basis=check["basis"],
                    supports="Check the selector against the template and inspect the endpoint field.",
                    challenges="An unavailable, unrelated or ambiguous Service leaves the comparison open.")
    elif mode in {"coverage","reuse"} and after_list and facts["unresolved"] and not facts["wide"]:
        wire = dict(tool="GetResources",arguments=dict(resource_type="services",
                    namespace=ledger.namespace,output_wide=True),basis=facts["tables"][-1],
                    supports="Compare Service selectors for empty rows with the observed workload template.",
                    challenges="Missing, inconsistent or mismatching selectors do not link the workload.")
    else:
        return default
    return select_check([wire],ledger,registry)[0] or default
