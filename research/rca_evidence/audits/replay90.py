"""Frozen development replay: policy runs and capability checks are disjoint."""
from collections import Counter
from contextlib import redirect_stdout
from io import StringIO
import json
import re
from tempfile import TemporaryDirectory
from pathlib import Path
from unittest.mock import patch

import replay88 as base
import replay89 as old
from controller87 import stage, engine, REPO, need, digest, dump, BASE, FIRST, capture
from discriminate90 import MODES, scope, plan, evaluate_gap, feedback
from contrast89 import CORDON, ANTI, TAINT, SELECTOR
from observation_helpers import field, response_status, rows, named

LOCK="6b8a60688409a59f59994a33b4816f60b351c656faadd414cf1ae826b92c3145"


def capabilities(l,reg,s):
    """Independent source inspection only. Never append these responses or feed them to a policy."""
    from runtime.core import ToolExecutor
    executor=ToolExecutor(reg)
    count=Counter()
    def fetch(tool,**kw):
        count[tool]+=1
        r=executor.execute(tool,kw)
        return r["observation"] if not r["error"] and isinstance(r["observation"],str) else ""

    ns=l.namespace
    names=set(s["nodes"])
    pod=s["pod"]
    raw=fetch("GetResources",resource_type="nodes",show_labels=True)
    node_rows=rows(raw,["NAME","STATUS","ROLES"])
    need(names==set(node_rows),"Different inventory")
    control=[n for n,row in node_rows.items() if set(row[2].split(",")) & {"master","control-plane"}]
    events=fetch("GetResources",resource_type="events",namespace=ns)
    app=fetch("GetAppYAML",app_name=s["app"])
    dep=fetch("DescribeResource",resource_type="deployments",namespace=ns,name=s["app"])
    need(named(dep,ns,s["app"]) and field(dep,"NewReplicaSet").split()[:1]==[s["rs"]],"Unstable rollout")
    hints=Counter()
    def mentions(raw):
        return bool(re.search(r"(?<![\w.-])"+re.escape(pod)+r"(?![\w.-])|\bFailedScheduling\b",raw))
    def service(n,svc):
        data=fetch("CheckNodeServiceStatus",node_name=n,service_name=svc)
        ok=field(data,"Node")==n and field(data,"Service")==svc
        hints[svc+"_bound"]+=int(ok)
        hints[svc+"_target_or_failure"]+=int(ok and mentions(data))
    for n in sorted(names):
        nd=fetch("DescribeResource",resource_type="nodes",name=n)
        need(field(nd,"Name")==n,"Wrong node")
        block=nd.partition("Events:")[2]
        hints["node_transition_lines"]+=len(re.findall(r"\bNormal\s+Node(?:Not)?Schedulable\b",block))
        hints["node_mutation_hints"]+=int(bool(re.search(r"\b(?:taints?|labels?|untainted|tainted|relabeled)\b",block,re.I)))
        hints["node_target_or_failure"]+=int(mentions(block))
        service(n,"kubelet")
    for n in control:
        service(n,"kube-scheduler")
    lines=[x for x in s["p"][1].splitlines() if "FailedScheduling" in x]
    return dict(calls=dict(count),hints=dict(hints),event_status=response_status(events),
                event_target_or_failure=mentions(events),empty_event_message=events.strip()==f"No resources found in {ns} namespace.",
                app_managed_fields=bool(re.search(r"(?m)^\s*managedFields:",app)),
                previous_rs_shown=field(dep,"OldReplicaSets") not in ("","<none>"),
                named_rejection=any(re.search(r"(?<![\w.-])"+re.escape(n)+r"(?![\w.-])",line)
                                    for n in names for line in lines),
                yaml_option="output_yaml" in reg["GetResources"].args_schema.model_fields)


def simulate(l,reg,mode):
    result=old.simulate(l,reg,mode)
    contrast,_=evaluate_gap(l)
    result["contrast"]=contrast
    result["projection"]=feedback(contrast)
    if contrast:
        valid={e["step"] for e in l.entries if e["status"]=="observed" and not e["error"]}
        need(set(contrast["refs"])<=valid and not contrast["strict_exclusion"],"Unbound inference")
        if mode=="targeted":
            result["probe"]=capabilities(l,reg,scope(l))
    return result


def unpack(row,mode):
    value=row["arms"][mode]
    return row["arms"][value["same_as"]] if "same_as" in value else value


def metrics(rows,mode):
    stat=Counter()
    for r in rows:
        a=unpack(r,mode)
        c=a["contrast"]
        control=unpack(r,"combined")
        stat.update(lost_vs_combined=len(set(control["score"]["hits"])-set(a["score"]["hits"])),
                    bm_lost_vs_combined=int(control["after"]["bm"] and not a["after"]["bm"]),
                    ee_lower_vs_combined=int(control["score"]["ee"]>a["score"]["ee"]),
                    ee_higher_vs_combined=int(control["score"]["ee"]<a["score"]["ee"]))
        if c:
            stat[c["result"]]+=1
            stat["history_"+c.get("transition","na")]+=1
            stat["aligned_"+c.get("conditional_order","na")]+=1
            stat["strict_incident_order"]+=int(c["incident_order"]!="unknown")
    return dict(stat)


def score(records,frozen,runs):
    saved=(old.HERE/"experiments/results/EVIDENCE_CONTRAST.json").read_text()
    need(digest(saved)==LOCK,"Phase 89 changed")
    reference=json.loads(saved)
    with patch.object(old,"MODES",MODES):
        result=old.score(records,frozen,runs)
    panel=[]
    for row,(_,arms),ref,(b,_,_) in zip(result["rows"],runs,reference["rows"],frozen,strict=True):
        need(row["id"]==ref["id"] and row["correct"]==ref["correct"],"Cohort changed")
        expanded={m:dict(unpack(row,m)) for m in MODES}
        for mode in ("current","direct","combined","selective"):
            need(dump(expanded[mode])==dump(unpack(ref,mode)),"Frozen control changed")
        for mode in MODES:
            expanded[mode]["contrast"]=arms[mode]["contrast"]
        row["arms"]=expanded
        target=expanded["targeted"]
        if target["contrast"]:
            draft=b["draft"][0]
            role={TAINT:"taint",CORDON:"cordon",ANTI:"anti",SELECTOR:"selector"}.get(draft["root_cause"],"other")
            panel.append(dict(id=row["id"],case=row["case"],correct=row["correct"],draft_role=role,
                              observed=target["contrast"],projection=arms["targeted"]["projection"],probe=arms["targeted"]["probe"],
                              extra=[e["goal"] for e in target["events"]]))
        for i,m in enumerate(MODES):
            prior=next((k for k in MODES[:i] if expanded[k]==expanded[m]),None)
            if prior:
                expanded[m]=dict(same_as=prior)
    for group,items in (("all",result["rows"]),("wrong",[r for r in result["rows"] if not r["correct"]]),
                        ("correct",[r for r in result["rows"] if r["correct"]])):
        for mode in MODES:
            result["summary"][group][mode].update(metrics(items,mode))
    result["panel"]=panel
    result["probe_calls"]=sum(sum(x["probe"]["calls"].values()) for x in panel)
    return result


def main():
    if not __debug__:
        raise RuntimeError("Assertions required")
    with TemporaryDirectory() as d,redirect_stdout(StringIO()):
        _,records=stage(Path(d))
        with engine(REPO) as rt:
            rules=rt.component.load_rules()
            frozen=[capture(rec,rt,rules) for rec in records]
            need(digest(dump([r[0] for r in frozen]))==BASE and digest(dump([r[1] for r in frozen]))==FIRST,
                 "Historical binding changed")
            with patch.object(base,"plan",plan),patch.object(base,"simulate",simulate), \
                 patch.object(base,"DEPTH",old.WINDOW),patch.object(base,"MODES",MODES):
                runs=[base.experiment(rec,rt,rules) for rec in records]
            lock=digest(dump(runs))
            return dict(base=BASE,phase72=FIRST,phase89=LOCK,freeze=lock,model_calls=0,
                        **score(records,frozen,runs))


if __name__=="__main__":
    report=main()
    records=report.pop("rows")
    print(json.dumps(report,sort_keys=True,indent=2)[:-1].rstrip()+',\n  "rows": [')
    print(",\n".join("    "+json.dumps(r,sort_keys=True,separators=(",",":")) for r in records))
    print("  ]\n}")
