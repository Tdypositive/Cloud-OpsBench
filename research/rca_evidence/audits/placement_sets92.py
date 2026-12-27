"""Offline only. Test displayed node filters without choosing a root cause."""
from collections import Counter
from itertools import combinations
import re
from cdea_node_probe import node_history

from asrs_scheduling import CORDON, SELECTOR, TAINT, CORDON_TAINT, event_counts
from contrast89 import description, scoped_read, unique
from observation_helpers import field, label_map, resource_type
from placement_observations import displayed_values, parse_tolerations, parse_node_taints, tolerated

KEYS = {CORDON:"cordon", SELECTOR:"selector", TAINT:"ordinary_taint"}
LIMIT = ("Displayed filters only. Counts do not rank causes. Other constraints, incident order "
         "and the initiating change remain unresolved.")


def compare(nodes, blocked):
    """Inclusion-minimal relaxations are exactly the minimal per-node blocker sets."""
    domain = set(nodes)
    if (not domain or len(domain) != len(nodes) or not blocked
            or any(v is None or len(set(v))!=len(v) or not set(v) <= domain for v in blocked.values())):
        return None
    groups = Counter(frozenset(k for k,v in blocked.items() if n in v) for n in domain)
    if frozenset() in groups:
        return None  # At least one node already clears everything displayed.
    minimal = [s for s in groups if not any(t < s for t in groups)]
    return dict(nodes=len(domain), blocked={k:len(v) for k,v in blocked.items()},
                alone={k:groups[frozenset([k])] for k in blocked},
                minimal=sorted(sorted(s) for s in minimal))


def allocation(eligible, required):
    """Hall's condition on clause types. Check existence only, never assign rejection identities."""
    if sum(required.values()) != len(eligible) or any(n < 1 for n in required.values()):
        return False
    for n in range(1, len(required)+1):
        for group in combinations(required, n):
            if sum(required[k] for k in group) > sum(not opts.isdisjoint(group) for opts in eligible):
                return False
    return True


def labels(raw):
    rows = displayed_values(raw, "Node-Selectors")
    if rows is None or len(re.findall(r"(?m)^Node-Selectors:", raw)) != 1:
        return None
    if not rows:
        return {}
    text = ",".join(rows)
    m = label_map(text)
    if not m or len(m) != len(text.split(",")) or any(not k or "=" in v or re.search(r"\s",k+v) for k,v in m.items()):
        return None
    return m


def filters(raw, cluster, event):
    if not cluster or cluster["count"] != event["nodes"]:
        return None
    sel = labels(raw)
    rules = parse_tolerations(raw)
    if sel is None or rules is None or len(re.findall(r"(?m)^Tolerations:", raw)) != 1:
        return None
    counts, taints, unknown = event_counts(event["restrictions"])
    if unknown or not counts or not set(counts) <= KEYS.keys() or len(taints)>1:
        return None  # Ambiguous taint identities cannot be pooled.
    blocked = {key:set() for key in KEYS.values()}
    eligible, names = [], []
    for node in cluster["nodes"]:
        n, values = node["name"], node["labels"]
        parsed = parse_node_taints(node["taints"])
        if (not n or node.get("status") != "Ready" or parsed is None
                or any(not isinstance(k,str) or not isinstance(v,str) for k,v in values.items())):
            return None
        names.append(n)
        opts = set()
        if any(values.get(k) != v for k,v in sel.items()):
            blocked["selector"].add(n)
            opts.add(SELECTOR)
        for key,value,effect in parsed:
            if effect not in ("NoSchedule","NoExecute") or tolerated((key,value,effect),rules):
                continue
            if key == CORDON_TAINT and effect == "NoSchedule":
                blocked["cordon"].add(n)
                opts.add(CORDON)
            else:
                blocked["ordinary_taint"].add(n)
                if key+": "+value not in taints:
                    return None
                opts.add(TAINT)
        eligible.append(opts)
    if (not allocation(eligible, counts)
            or {k for k,v in KEYS.items() if blocked[v]} != set(counts)):
        return None
    return compare(names, blocked)


def screen(ledger):
    """Only Pod-local facts. Do not infer a workload from a label."""
    if ledger.state.get("conflicts") or ledger.state.get("conflicting_pods"):
        return None
    pair = unique((j,p) for j,p in ledger.facts("pod") if p.get("status")=="Pending")
    inventory = unique(ledger.facts("cluster"))
    if not pair or not inventory:
        return None
    j,p = pair
    source = scoped_read(ledger,{"pods"},p["name"])
    if not source or source[0]!=j or len(p["scheduler_events"])!=1:
        return None
    raw = source[1]
    if (field(raw,"Node")!="<none>" or sum(e["tool"]=="GetClusterConfiguration"
                                            for e in ledger.entries)!=1):
        return None
    if any(len(re.findall("(?m)^"+key+":",raw))!=1
           for key in ("Name","Namespace","Status","Node","Controlled By")):
        return None
    result = filters(raw,inventory[1],p["scheduler_events"][0])
    owner = p.get("owner","").split("/")
    if not result or len(owner)!=2 or owner[0]!="ReplicaSet" or not owner[1]:
        return None
    refs = [j,inventory[0]]
    # A conflicting direct node description overrides a comparison based on the inventory.
    nodes = {n["name"]:n for n in inventory[1]["nodes"]}
    for e in ledger.entries:
        a = e["args"]
        if e["tool"]!="DescribeResource" or resource_type(a) not in ("node","nodes"):
            continue
        n = a.get("name")
        if n not in nodes or e["status"]!="observed" or e["error"]:
            return None
        ref = e["step"]
        text = ledger.raw(ref)
        shown = displayed_values(text,"Labels")
        taints = displayed_values(text,"Taints")
        state = field(text,"Unschedulable")
        disabled = CORDON_TAINT+":NoSchedule" in nodes[n]["taints"]
        if (field(text,"Name")!=n or state!=str(disabled).lower()
                or not shown or label_map(",".join(shown))!=nodes[n]["labels"]
                or taints is None or sorted(taints)!=sorted(nodes[n]["taints"])
                or node_history(text,n)["status"] in ("identity_unverified","state_unverified",
                                                      "ambiguous_event","state_conflict")):
            return None
        refs.append(ref)
    return dict(pod=j, owner=owner[1], refs=sorted(refs), result=result)


def owner_plan(ledger, registry, mode):
    if mode not in ("all","multiple"):
        raise ValueError(mode)
    s = screen(ledger)
    if not s or (mode=="multiple" and len(s["result"]["minimal"])<2):
        return None
    if scoped_read(ledger,{"replicasets"},s["owner"]) is not None:
        return None
    return description(ledger,registry,"bind_filters","replicaset",s["owner"],s["pod"],
                       "Does the observed Pod owner bind this comparison to one workload?")


def template_labels(raw):
    """Read one indented selector block, including wrapped label pairs."""
    lines = raw.splitlines()
    idx = [i for i,line in enumerate(lines) if line.lstrip().startswith("Node-Selectors:")]
    if len(idx)!=1:
        return None
    i = idx[0]
    width = len(lines[i])-len(lines[i].lstrip())
    block = [lines[i].lstrip()]
    for line in lines[i+1:]:
        if not line.strip() or len(line)-len(line.lstrip())<=width:
            break
        block.append(" "+line.strip())
    return labels("\n".join(block)+"\n")


def packet(ledger, bound=False):
    """Offline comparison only. Separate local evidence from owner-confirmed evidence."""
    s = screen(ledger)
    if not s:
        return None
    p = dict(ledger.facts("pod"))[s["pod"]]
    owner = scoped_read(ledger,{"replicasets"},s["owner"])
    if owner is False or (bound and not owner):
        return None
    refs = s["refs"]
    if owner:
        app = (p.get("labels") or {}).get("app")
        if (not app or len(re.findall(r"(?m)^Controlled By:",owner[1]))!=1
                or field(owner[1],"Controlled By")!="Deployment/"+app
                or template_labels(owner[1])!=labels(ledger.raw(s["pod"]))):
            return None
        refs = sorted(refs+[owner[0]])
    return dict(refs=refs, pod_step=s["pod"], scope="owner_bound" if owner else "pod_only",
                **s["result"], limit=LIMIT)
