"""Detached controls. No synthetic records are sent to a model or an official scorer."""
from collections import Counter
import re
from types import SimpleNamespace as NS

from asrs_snapshot import ACCOUNT_CAUSE
from cdea_quiet_placement import PlacementLedger
from creation_purpose86 import profile
from object_trajectory import need
from observation_helpers import resource_type
from purpose85 import evidence
from cdea_selector_context import _template

EP = "NAME ENDPOINTS AGE\n"
SERV = "NAME TYPE CLUSTER-IP EXTERNAL-IP PORT(S) AGE SELECTOR\n"


def channels(labels):
    key,value = sorted(labels.items())[0]
    selector = key+"="+value
    def service(name,sel):
        return name+" ClusterIP 10.0.0.1 <none> 80/TCP 1m "+sel+"\n"
    single = SERV+service("alpha",selector)
    empty = EP+"alpha <none> 1m\n"
    return {
        "empty": (empty,single,1),
        "populated": (EP+"alpha 10.0.0.2:80 1m\n",single,0),
        "mismatched_selector": (empty,SERV+service("alpha",selector+"-other"),0),
        "two_matching": (empty+"beta <none> 1m\n",single+service("beta",selector),2),
        "missing": ("No resources found",single,0),
    }


def retime(text,account_age,quota_age,reverse):
    """Two isolated rejection lines, same workload and controller. Remove aggregate spans."""
    lines = text.splitlines()
    failures = [line for line in lines if re.match(r"^\s*Warning\s+FailedCreate\s",line)]
    account, = [l for l in failures if 'serviceaccount "' in l]
    quota = next(l for l in failures if "exceeded quota:" in l)
    rows = []
    for line,age in ((account,account_age),(quota,quota_age)):
        rows.append(re.sub(r"^(\s*Warning\s+FailedCreate\s+)\S+(?:\s+\(x\d+ over \S+\))?",
                           lambda m:m[1]+age,line))
    return "\n".join([l for l in lines if l not in failures]+(rows[::-1] if reverse else rows))+"\n"


def controls(rt,prefix,contrast_steps):
    rules = rt.component.load_rules()
    dep,rs = [s for s in prefix if s["action_name"]=="DescribeResource"
              and resource_type(s["action_input"]) in ("deployments","replicasets")]
    ns = dep["action_input"]["namespace"]
    labels = _template(dep["observation"])
    def init():
        ledger = PlacementLedger(ns,rt.component,rules)
        ledger.append(NS(**dep))
        return ledger

    records = Counter()
    for order,(age_a,age_q) in {
        "quota_recent":("90s","20s"), "account_recent":("20s","90s"),
        "overlap":("20s","21s")}.items():
        for reverse in (True,False):
            row = dict(rs,observation=retime(rs["observation"],age_a,age_q,reverse))
            for kind,(table,services,count) in channels(labels).items():
                ledger = init()
                ledger.append(NS(**row))
                before = profile(ledger)
                pair = before["mechanisms"]
                need(len(pair)==2,"Lost synthetic mechanism")
                expected = [c for c in pair if order=="overlap" or
                            (c.startswith(ACCOUNT_CAUSE+"@"))==(order=="account_recent")]
                need(before["linked"]==expected,"Wrong controller chronology")
                for k,data in (("endpoints",table),("services",services)):
                    args = dict(namespace=ns,resource_type=k)
                    if k=="services":
                        args["output_wide"]=True
                    ledger.append(NS(step_id=ledger.entries[-1]["step"]+1,action_type="tool",
                                     action_name="GetResources",action_input=args,observation=data,error=None))
                    need(profile(ledger)==before,"Downstream observation changed the rejection profile")
                need(len(evidence(ledger,labels)["paired"])==count,"Endpoint control ineffective")
                records[order]+=1
                records[kind]+=1
    # Only substitute account identity or quota detail in the otherwise real direct path.
    listing,account,quota = contrast_steps
    extra = {}
    for name,body in {
        "missing_account":"No resources found",
        "wrong_namespace":re.sub(r"(?m)^Namespace:.*$","Namespace: alternate",account["observation"]),
        "wrong_account":re.sub(r"(?m)^Name:.*$","Name: alternate",account["observation"]),
        "wrong_quota":re.sub(r"(?m)^Name:.*$","Name: alternate",quota["observation"]),
    }.items():
        ledger=init()
        for s in (rs,listing,account,quota):
            raw = body if s is (quota if name=="wrong_quota" else account) else s["observation"]
            ledger.append(NS(**dict(s,observation=raw)))
        state = profile(ledger)
        historical = "historical" in state["relations"].values()
        need(not state["strict"] and not state["bounded"] and historical==(name=="wrong_quota"),
             "Invalid source elevated")
        extra[name]=dict(historical=historical,bounded=state["bounded"])
    return dict(timing_by_service=dict(records),source_controls=extra,fixture_count=1)
