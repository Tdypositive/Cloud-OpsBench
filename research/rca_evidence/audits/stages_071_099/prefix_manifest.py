"""Test actual peer manifest content independently of milestone credit."""
from collections import Counter,defaultdict
from contextlib import redirect_stdout
from io import StringIO
from pathlib import Path
import re
import sys
from tempfile import TemporaryDirectory

from prefix_roles import stage, engine, REPO, trace_roles, endpoints, tool_steps, read, need, digest, dump, lookup
from evidence_ledger import deployment_manifest
from cdea_manifest_route import _UniqueLoader
import yaml

ROLES = "a6cf9272acfaed1619509b8f677e58ebfa80515a8925898c08d12dfce143db40"


def ports(steps,ns):
    tables = []
    for s in steps:
        a = s.get("action_input") or {}
        if (s.get("error") or s["action_name"]!="GetResources" or a.get("namespace")!=ns or
                a.get("resource_type") not in {"service","services","svc"} or a.get("name") or a.get("label_selector")):
            continue
        lines = (s.get("observation") or "").splitlines()
        if not lines or lines[0].split()[:5]!=["NAME","TYPE","CLUSTER-IP","EXTERNAL-IP","PORT(S)"]:
            continue
        table = {}
        for line in lines[1:]:
            parts = line.split()
            if len(parts)<6 or parts[0] in table:
                table = {}
                break
            table[parts[0]] = sorted(set(re.findall(r"(?:^|,)(\d+)(?::\d+)?/TCP(?:$|(?=,))",parts[4])))
        if table:
            tables.append(table)
    return tables[0] if tables and all(t==tables[0] for t in tables) else {}


def inspect(raw,ns,app,table,peer):
    try:
        docs = list(yaml.load_all(raw,Loader=_UniqueLoader))
    except (ValueError,yaml.YAMLError):
        return dict(parsed=False)
    spec = deployment_manifest(raw,ns,app)
    if not spec:
        return dict(parsed=False)
    containers = spec.get("template",{}).get("spec",{}).get("containers",[])
    env = [e for c in containers for e in c.get("env",[]) or []]
    _,addresses = endpoints(raw,ns,app)
    known = [(h,p) for h,p in addresses if h in table]
    tcp = [(h,p) for h,p in known if p and table[h]]
    declared = sorted(set(str(p["port"]) for d in docs if isinstance(d,dict) and d.get("kind")=="Service" and
                      d.get("metadata",{}).get("name")==peer and d["metadata"].get("namespace")==ns
                      for p in d.get("spec",{}).get("ports",[]) if p.get("protocol","TCP")=="TCP" and "port" in p))
    return dict(parsed=True,containers=len(containers),env=len(env),
                indirect=sum("valueFrom" in e for e in env),
                address_count=len(addresses),in_table=len(known),comparable=len(tcp),
                unlisted_simple=sum("." not in h and h not in table for h,p in addresses) if table else None,
                port_difference=sum(p not in table[h] for h,p in tcp),
                to_peer=sum(h==peer for h,p in addresses),
                peer_port_match=any(h==peer and p in table[h] for h,p in tcp),
                manifest_service_matches_table=(declared==table[peer]) if declared and peer in table else None)


def audit(rec,x):
    steps = tool_steps(rec)
    ns = read(rec[0])["metadata"]["namespace"]
    table = ports(steps,ns)
    peer = x["target"]
    logs = [(app,raw) for _,app,raw in x["logs"] if peer in lookup(raw)]
    owners = {app for app,raw in logs}
    senders = [inspect(s["observation"],ns,s["action_input"]["app_name"],table,peer)
               for s in steps if s["action_name"]=="GetAppYAML" and not s.get("error") and
               (s.get("action_input") or {}).get("app_name") in owners]
    return dict(peer_in_table=peer in table,lookup_equals_peer=bool(logs),reporters=senders,
                peer=inspect(x["added"]["observation"],ns,peer,table,peer),
                probe_on_listed_port=any(app==peer and str(port) in table.get(peer,[]) and ok
                    for _,app,port,failed,ok in x["probes"]))


def main():
    with TemporaryDirectory() as d,redirect_stdout(StringIO()):
        _,records = stage(Path(d))
        with engine(REPO) as rt:
            rules = rt.component.load_rules()
            roles = [trace_roles(rec,rt,rules) for rec in records]
        need(digest(dump(roles))==ROLES,"Different role probe")
        pairs = [(rec,x,audit(rec,x)) for rec,x in zip(records,roles,strict=True) if "added" in x]
        out = dict(freeze=dict(roles=ROLES,content=digest(dump([v for _,_,v in pairs]))))
        sys.path.insert(0,str(REPO/"agents/cloudops_skill_agent"))
        from evaluation import load_ground_truth, prediction_scores
        groups = defaultdict(list)
        for rec,x,v in pairs:
            case = rec[1]
            label = load_ground_truth(REPO/"process-label/boutique"/case[0],case[1])
            g = prediction_scores([rec[3][0]],label)
            groups[case].append(dict(v,peer_is_expected="app/"+x["target"]==label["fault_object"],
                                 lead_correct=bool(g["JRA"]),lead_object=bool(g["CA"])))
        for i,items in enumerate(groups.values(),1):
            out["group"+str(i)] = items
    for key,v in out.items():
        print("AUDIT73",key,dump(v))


if __name__=="__main__":
    main()
