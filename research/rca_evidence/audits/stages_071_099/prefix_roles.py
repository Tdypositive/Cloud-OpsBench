"""Audit object roles on name lookup failures and actual equal-count controls, development only."""
from collections import Counter, defaultdict
from contextlib import redirect_stdout
from io import StringIO
from pathlib import Path
import re
import sys
from tempfile import TemporaryDirectory
from types import SimpleNamespace

from prefix_horizon import (capture, BASE, FIRST, LATER, stage, read, engine, REPO, digest, dump, need,
                            tool_steps, metrics, window, delta, score, role, kind, gap)
from object_trajectory import snapshot
from object_counterexamples import mentions
from cdea_actions import select_check
from asrs_workload import service_inventory_refs
from evidence_ledger import deployment_manifest

OBS = "6214e26b0f095a8657c1fef2fbadfce4d69c9a77990813fe70cb8e9c50f5a370"


def endpoints(raw,ns,app):
    spec = deployment_manifest(raw,ns,app)
    out = []
    if spec:
        for container in spec.get("template",{}).get("spec",{}).get("containers",[]) or []:
            for e in container.get("env",[]) or []:
                val = str(e.get("value",""))
                match = re.fullmatch(r"(?:[a-z]+://)?([a-z0-9][a-z0-9.-]*)(?::([0-9]+))?(?:/.*)?",val)
                if match and (match[2] or re.search("HOST|ADDR|URL|ENDPOINT",e.get("name",""),re.I)):
                    out.append((match[1],match[2]))
    return bool(spec), sorted(set(out),key=repr)


def lookup(raw):
    return sorted(set(re.findall(r"\blookup\s+([a-z0-9][a-z0-9.-]*)",raw,re.I)))


def alias(host,name):
    if not name:
        return "other"
    if host==name:
        return "exact"
    if host.startswith(name+"."):
        return "qualified"
    if re.search(r"(?<![a-z0-9])"+re.escape(name)+r"(?![a-z0-9])",host):
        return "segment"
    return "other"


def single_peer(raw,reporter,names):
    if not lookup(raw) or "no such host" not in raw.lower():
        return None
    peers = {x for x in names if x!=reporter and mentions(raw,"app/"+x)}
    return next(iter(peers)) if len(peers)==1 else None


def trace_roles(rec,rt,rules):
    from tools.cloudops import create_k8s_tools, build_tool_registry
    ns = read(rec[0])["metadata"]["namespace"]
    ledger = gap.OnlineLedger(ns,rt.component,rules)
    logs,configs,names,probes = [],[],set(),[]
    for idx,s in enumerate(tool_steps(rec),1):
        ledger.append(SimpleNamespace(**s))
        e = ledger.entries[-1]
        if e["status"]!="observed":
            continue
        a,raw = e["args"],s["observation"]
        if e["tool"]=="GetAppYAML":
            app = a.get("app_name")
            configs.append((idx,app,*endpoints(raw,ns,app)))
        if a.get("namespace")!=ns:
            continue
        if e["tool"]=="GetResources" and a.get("resource_type") in ("services","service","svc"):
            if not a.get("name") and not a.get("label_selector") and raw.splitlines()[0].split()[:3]==["NAME","TYPE","CLUSTER-IP"]:
                names.update(line.split()[0] for line in raw.splitlines()[1:] if line.strip())
        if e["tool"]=="GetErrorLogs" and lookup(raw):
            logs.append((idx,a.get("service_name"),raw))
        if e["tool"]=="CheckServiceConnectivity":
            probes.append((idx,a.get("service_name"),a.get("port"),raw.strip().lower()=="connection failed",
                           bool(re.search(r"\bsuccess(?:ful|fully)?\b|\bsucceeded\b|\bconnected\b",raw,re.I))))
    targets = {single_peer(raw,owner,names) for _,owner,raw in logs}
    targets.discard(None)
    result = dict(logs=logs,configs=configs,names=sorted(names),probes=probes,stop="no_unique_peer")
    if len(targets)!=1:
        return result
    peer, = targets
    result["target"] = peer
    refs = service_inventory_refs(ledger,peer)
    if not refs:
        result["stop"] = "unbound"
        return result
    case = rec[1]
    reg = build_tool_registry(create_k8s_tools(str(REPO/"benchmark/boutique"/case[0]/case[1]),
                                               system="boutique",fault_category=case[0]))
    offers = [dict(tool="GetAppYAML",arguments={"app_name":peer},basis=ref,
                   supports="The peer template exposes a conflicting address.",
                   challenges="The peer template provides no conflicting address.") for ref in refs]
    action,_ = select_check(offers,ledger,reg)
    if not action:
        result["stop"] = "not_admitted"
        return result
    raw,e = gap.read_once(ledger,reg,action)
    result.update(stop=e["status"],added=dict(action_type="tool",action_name=e["tool"],
                  action_input=e["args"],observation=raw),pool=snapshot(gap.candidate_view(ledger,[])))
    return result


def details(rec,x,ann,label,lead,grade):
    from evaluation import agent_trajectory
    from evaluation_utils.matcher import tool_use_matches,pattern_matches
    owner = lead["fault_object"].partition("/")[2]
    obj = label["fault_object"].partition("/")[2]
    steps = tool_steps(rec)
    if "added" in x:
        steps.append(x["added"])
    summary = dict(stop=x["stop"],target_expected=x.get("target")==obj,
                   pool_hit=any(grade(p)["JRA"] for p in x.get("pool",[])),logs=[],configs=[],probes=[],yaml_checks=[])
    for i,app,raw in x["logs"]:
        hosts = lookup(raw)
        summary["logs"].append(dict(i=i,lead=app==owner,expected=app==obj,no_host="no such host" in raw.lower(),
            hosts=[dict(listed=h in x["names"],expected=alias(h,obj),lead=alias(h,owner)) for h in hosts]))
    for i,app,parsed,addresses in x["configs"]:
        raws = [raw for _,a,raw in x["logs"] if a==app]
        summary["configs"].append(dict(i=i,parsed=parsed,lead=app==owner,expected=app==obj,
            endpoints=len(addresses),matching_lookup=sum(any(h in lookup(raw) for raw in raws) for h,p in addresses),
            exact_expected=sum(h==obj for h,p in addresses),qualified_expected=sum(alias(h,obj)=="qualified" for h,p in addresses),
            listed=sum(h in x["names"] for h,p in addresses),
            lookup_unlisted=sum(h not in x["names"] and any(h in lookup(raw) for raw in raws) for h,p in addresses)))
    for i,app,port,failed,success in x["probes"]:
        summary["probes"].append(dict(i=i,expected=app==obj,generic_failure=failed,success_text=success,
            port_matches_config=any(h==app and str(port)==p for _,_,_,addrs in x["configs"] for h,p in addrs)))
    for n,m in enumerate(ann.milestones,1):
        for u in m.admissible_tool_uses:
            if u.tool_name!="GetAppYAML":
                continue
            checks = []
            for j,t in enumerate(agent_trajectory({"steps":steps}),1):
                if t.tool_call.tool_name!=u.tool_name:
                    continue
                checks.append(dict(i=j,args=tool_use_matches(t.tool_call,u),patterns=[
                    bool(pattern_matches(p,t.observation)) for p in u.evidence_patterns]))
            summary["yaml_checks"].append(dict(milestone=n,role=role(u.arguments,obj,owner),checks=checks))
    s = score(ann,steps)
    summary.update(coverage=s.milestone_coverage,ordered=s.evidence_order_coverage,complete=bool(s.process_complete))
    return summary


def main():
    with TemporaryDirectory() as d, redirect_stdout(StringIO()):
        _,records = stage(Path(d))
        with engine(REPO) as rt:
            rules = rt.component.load_rules()
            data = [capture(rec,rt,rules) for rec in records]
            need([digest(dump([r[i] for r in data])) for i in (0,1,2)]==[BASE,FIRST,LATER],"Drift")
            need(digest(dump([r[3:] for r in data]))==OBS,"Evidence changed")
            roles = [trace_roles(rec,rt,rules) for rec in records]
        out = dict(freeze=dict(observations=OBS,roles=digest(dump(roles))))
        sys.path.insert(0,str(REPO/"agents/cloudops_skill_agent"))
        from evaluation import load_ground_truth, prediction_scores, load_process_annotation
        totals, flow = defaultdict(Counter), Counter()
        loss = 0
        for rec,(b,v,w,calls,_),x in zip(records,data,roles,strict=True):
            case = b["case"]
            root = REPO/"process-label/boutique"/case[0]
            label = load_ground_truth(root,case[1])
            def grade(p):
                return prediction_scores([p],label)
            lead = b["draft"][0]
            flow.update(n=1,lookup=int(bool(x["logs"])),eligible=int(bool(x.get("target"))),
                        reads=int("added" in x),observed=int(x["stop"]=="observed"))
            ann = load_process_annotation(root,case[1])
            if "added" in x:
                before = score(ann,tool_steps(rec))
                after = score(ann,tool_steps(rec)+[x["added"]])
                flow.update(increase=int(after.milestone_coverage>before.milestone_coverage),
                            more_complete=int(after.process_complete and not before.process_complete))
            if not grade(lead)["CA"] and kind(label["fault_object"])=="app":
                samples = [(rec,x)]+[(s,z) for s,(r,*_),z in zip(records,data,roles,strict=True)
                                    if r is not b and r["case"]==case]
                for i,(s,z) in enumerate(samples):
                    out["app"+str(i)] = details(s,z,ann,label,lead,grade)
            if not v.get("inventory",{}).get("walk"):
                continue
            m = metrics(rec,v,w,calls,ann,grade)
            for h in (1,2,3,4):
                row = m[h]
                for arm in ("early","delay","defer_busy"):
                    if row["native"]["reads"]==row[arm]["reads"]==h and row[arm]["extra"]:
                        for name in ("native",arm):
                            totals[arm+str(h)+"_"+name].update(delta(row[name],row["native"]))
            if any(p["mc"]<m[4]["native"]["mc"] for p in m[4].values()):
                loss += 1
                report = {}
                for arm,p in m[4].items():
                    upto,walk = window(v,w,arm,4)
                    steps = tool_steps(rec)[:upto]+[calls[y["receipt"]] for y in walk]
                    result = score(ann,steps)
                    hits = {j:result.established[a.milestone_id].tool_name for j,a in enumerate(ann.milestones,1)
                            if a.milestone_id in result.established}
                    report[arm] = dict(reads=p["reads"],mc=p["mc"],hits=hits)
                out["loss"+str(loss)] = report
        need(loss==17,"Loss count changed")
        out.update(totals)
        out["flow"] = flow
    for key,value in out.items():
        print("AUDIT73",key,dump(value))


if __name__=="__main__":
    main()
