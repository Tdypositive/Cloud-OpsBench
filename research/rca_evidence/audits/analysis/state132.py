"""132: read-only projection from hash-checked panel records. No tool or model dispatch."""
from collections import Counter
import json
import re
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace as NS

import panel131 as p
from score131 import snapshot
from cdea_workload_checks import signals
from cdea_advisor import CDEAAdvisor
from cdea_gap_guidance import render
from cdea_scoped_checks import ports

require, digest = p.require, p.digest
NSPACE = "boutique"


def arguments(row):
    # Resolve the public action digest against the finite vocabulary actually used.
    tool = row["tool"]
    if tool == "GetResources":
        options = [dict(namespace=NSPACE, resource_type=row["resource"],
                        **({"output_wide": True} if row["wide"] else {}))]
    elif tool == "SelectSymptom":
        skills = p.u.SymptomDagRegistry.load(p.u.AGENT / "harness/skills/boutique")
        options = [dict(symptom_id=s) for s in skills.dags]
    else:
        services = p.prev.base.KubernetesTools(str(p.u.ROOT/"benchmark"/row["case"])).log_services
        options = [(dict(namespace=NSPACE, service_name=s) if tool == "GetErrorLogs"
                    else dict(namespace=NSPACE, resource_type=row["resource"], name=s)) for s in services]
    args, = [a for a in options if digest(a) == row["args"]]
    return args


def recover(row, cache):
    # Use cache values as an archive, not as planner inputs. No new queries.
    args = arguments(row)
    tool = row["tool"]
    raw = None
    if tool == "SelectSymptom":
        require(row["observation"] is None and row["status"] == "internal", "unexpected internal")
    else:
        keyargs = dict(args)
        if tool == "GetResources":
            keyargs["name"] = ""
        elif tool == "DescribeResource":
            keyargs["resource_type"] = "services"
        values = [v for k,v in cache.items() if k.startswith(tool+":")
                  and json.loads(k.split(":",1)[1]) == keyargs]
        value, = values
        raw = json.dumps(value, indent=2, ensure_ascii=False) if tool == "GetErrorLogs" else value
        require(raw and p.sha(raw) == row["observation"], "frozen receipt drift")
    return NS(step_id=3, action_type="internal" if raw is None else "tool", action_name=tool,
              action_input=args, observation=raw, error=None)


def start(reg):
    ledger = p.u.audit.PlacementLedger(NSPACE)
    ledger.gap_history = p.prev.OnlineGapHistory()
    return NS(ledger=ledger, registry=reg, records=[])


def prefix(row, reg):
    ac, history = start(reg), []
    for step in row["prefix"]:
        p.u.audit.advance(ac, history, address=True)
        history.append(NS(**step))
        p.prev.observe(ac, history[-1])
    notice = p.u.audit.advance(ac, history, address=True)
    require(ac.records[-1]["packet"] == row["packet"] and notice and
            all(notice in row[k] for k in "ab"), "prefix notice")
    return ac, history


def project(row, reg, step, prompt, frozen=None):
    ac, history = prefix(row, reg)
    ledger = ac.ledger
    before = snapshot(ledger)
    step.prompt = prompt
    history.append(step)
    signal = []
    fields = []
    if step.action_type == "tool":
        p.prev.observe(ac, step)
        entry = ledger.entries[-1]
        signal = signals(step, entry, NSPACE)
        fields = sorted(entry["facts"])
        if frozen:
            require(entry["status"] == frozen["status"] and
                    entry["observation_sha256"] == frozen["observation"] and
                    ledger.actions[-1]["delta"]["kind"] == frozen["effect"], "append drift")
    if frozen:
        require(before == frozen["before"] and snapshot(ledger) == frozen["after"], "state drift")
    context = NS(metadata={"namespace":NSPACE}, history=ledger.steps)
    _, options, _ = CDEAAdvisor(None, reg, None).discovery_choices(context)
    delivery = p.u.audit.advance(ac, history, address=True)
    record = ac.records[-1]
    packet = record["packet"] or {}
    check = packet.get("check", {})
    args = check.get("arguments", {})
    require(record["request"] == 4 and delivery == render(record["packet"]), "render drift")
    if record["reason"] == "unchanged":
        require(len(record["frontier"]) == 1 and
                record["frontier"][0]["check"] == row["packet"]["check"], "different suppressed check")
    # Probe direct candidates separately, never run Supplements.after_native.
    choice, reason = p.prev.choose(ledger, reg)
    tcp = ports(ledger)
    if frozen and step.action_type == "tool":
        require(step.observation == ledger.raw(3), "missing raw reference")
    return dict(fields=fields, frontier=[x["goals"] for x in record["frontier"]],
                tcp_usable=sum(bool(v) for v in tcp.values()), tcp_unusable=sum(not v for v in tcp.values()),
                facts=len(ledger.state["F"]), hypotheses=len(ledger.state["H"]),
                questions=len(ledger.state["Q"]), gap_rows=len(ledger.gap_history.snapshot()),
                candidate_count=len(ledger.evaluated), signals=signal, discovery_choices=len(options),
                reason=record["reason"], goals=packet.get("goals",[]), refs=packet.get("refs",[]),
                next_tool=check.get("tool"), next_resource=args.get("resource_type"),
                target=args.get("name"), basis=check.get("basis"), rendered=bool(delivery),
                direct_pool=reason, direct_choice=bool(choice))


def visible(step):
    args, raw = step.action_input, step.observation
    if step.action_type == "internal":
        return dict(kind="symptom", symptom=args["symptom_id"])
    if step.action_name == "GetErrorLogs":
        return dict(kind="error_summary", service=args["service_name"],
                    lookup_error=bool(re.search(r"\blookup [\w.-]+ [^\n]{0,120}no such host", raw, re.I)))
    if step.action_name == "DescribeResource":
        return dict(kind="service_detail", service=args["name"],
                    fields=[k for k in ("Selector","Port","TargetPort","Endpoints") if k+":" in raw])
    kind = args["resource_type"]
    header, *body = [l.split() for l in raw.splitlines() if l.strip()]
    require(header[0] == "NAME" and len(set(r[0] for r in body)) == len(body), "ambiguous table")
    view = dict(kind=kind, columns=header, rows=len(body))
    if kind == "deployments":
        require(header[1] == "READY" and all(re.fullmatch(r"\d+/\d+", r[1]) for r in body), "readiness")
        view["shortfalls"] = {r[0]:r[1] for r in body if int(r[1].split("/")[0]) < int(r[1].split("/")[1])}
    if kind == "endpoints":
        view["empty"] = [r[0] for r in body if r[1] == "<none>"]
    return view


def controls(row, reg):
    # Isolate the contribution of readiness, type, scope and ambiguity in memory.
    def check(lines, resource="deployments", ns=NSPACE, header="NAME READY UP-TO-DATE AVAILABLE AGE"):
        step = NS(step_id=3, action_type="tool", action_name="GetResources", error=None,
                  action_input=dict(namespace=ns, resource_type=resource),
                  observation=header + "\n" + "\n".join(lines))
        result = project(row, reg, step, row["a"])
        return {k:result[k] for k in ("discovery_choices","reason","signals","target","goals")}
    missing = "alpha 0/1 0 0 1m"
    return {
        "zero_ready":check([missing]),
        "renamed":check(["bravo 0/1 0 0 1m"]),
        "positive_target":check(["alpha 0/3 0 0 1m"]),
        "all_ready":check(["alpha 1/1 1 1 1m"]),
        "scaled_zero":check(["alpha 0/0 0 0 1m"]),
        "partial":check(["alpha 1/3 1 1 1m"]),
        "two_shortfalls":check([missing, "bravo 0/2 0 0 1m"]),
        "other_namespace":check([missing], ns="other"),
        "same_name_service":check(["alpha ClusterIP 192.0.2.1 <none> 80/TCP 1m"],
                                   "services", header="NAME TYPE CLUSTER-IP EXTERNAL-IP PORT(S) AGE"),
        "empty_endpoint":check(["alpha <none> 1m"], "endpoints", header="NAME ENDPOINTS AGE"),
        "nonempty_endpoint":check(["alpha 192.0.2.2:80 1m"], "endpoints", header="NAME ENDPOINTS AGE"),
    }


def history119():
    # Read only actual steps in screened native CDEA records. No transplanted suffixes.
    out = []
    for r in p.prev.base.records():
        if r["arm"] != "native_cdea":
            continue
        advice = {x["request"]:x for x in r["advice"]}
        targets = [i for i,x in advice.items() if (x["packet"] or {}).get("goals") == ["readiness"]]
        for i in targets:
            require(not r["supplement"] or not any(e["charged"] for e in r["supplement"]), "extra read")
            ac = start(p.registry(r["case"]))
            segment = []
            for s in r["steps"][:i+1]:
                j = s["step_id"]
                if s["action_type"] != "tool":
                    continue
                p.prev.observe(ac, NS(**s))
                if j < i-1:
                    continue
                ledger = ac.ledger
                v = ledger.state["V"]
                packet = advice[j]["packet"] if j >= i else None
                if packet:
                    check = packet["check"]
                    require(check["tool"] == s["action_name"] and check["arguments"] == s["action_input"]
                            and render(packet) in s["prompt"] and r["steps"][j-2]["observation"] in s["prompt"],
                            "archived next input/action mismatch")
                segment.append(dict(step=j, resource=s["action_input"]["resource_type"],
                                    receipt_fields=sorted(ledger.entries[-1]["facts"]),
                                    goals=packet["goals"] if packet else [],
                                    matched_and_visible=bool(packet) if j>=i else None,
                                    hypotheses=len(v), gap_rows=len(ledger.gap_history.snapshot()),
                                    supported_BML=sum(all(x[k]=="supported" for k in "BML") for x in v.values()),
                                    supported_BMLX=sum(all(x[k]=="supported" for k in "BMLX") for x in v.values()),
                                    automatic=s["score"]["add"]))
            require(len(segment)==3 and [x["goals"] for x in segment]==[[],["readiness"],["rejection"]],
                    "unexpected archived segment")
            out.append(dict(case=r["case"], rep=r["round"], steps=segment))
    require(len(out)==2, "119 coverage")
    return sorted(out,key=lambda x:x["rep"])


def routes119():
    rows = []
    for r in p.prev.base.records():
        if r["arm"] != "native_cdea":
            continue
        for a in r["advice"]:
            packet = a["packet"]
            if not packet or packet.get("goals") != ["route_service"]:
                continue
            n = a["request"]
            prompt = r["steps"][n-1]["prompt"]
            refs = [r["steps"][i-1] for i in packet["refs"]]
            require(render(packet) in prompt and all(s["observation"] in prompt for s in refs), "route visibility")
            check = packet["check"]
            matched = [s["step_id"] for s in r["steps"][n-1:] if
                       s["action_name"] == check["tool"] and s["action_input"] == check["arguments"]]
            rows.append(dict(case=r["case"], rep=r["round"], request=n, refs=packet["refs"],
                             sources=[s["action_name"] for s in refs], first_match=min(matched,default=None)))
    require(len(rows)==2, "119 routing records")
    return sorted(rows,key=lambda x:x["rep"])


def review(tmp):
    _, panel, slots, requests, study = p.build(tmp)
    source = p.u.read(p.RESULTS/"PANEL131_LIVE.json")
    require(source["study"] == study and p.validate(slots, requests), "frozen payloads")
    seen, rows = {}, []
    caches = {r["case"]:p.u.read(p.u.ROOT/"benchmark"/r["case"]/"tool_cache.json") for r in panel}
    regs = {r["case"]:p.registry(r["case"]) for r in panel}
    for frozen, slot in zip(source["rows"],slots,strict=True):
        row = panel[slot["panel"]]
        case = row["case"]
        require(case == frozen["case"] and row["trace"] == frozen["trace"]
                and all(frozen[k] == v for k,v in slot.items()), "slot drift")
        step = recover(frozen, caches[case])
        reg = regs[case]
        v = visible(step)
        action = ((step.action_name,step.action_input["symptom_id"]) if step.action_type == "internal"
                  else p.prev.canonical(step.action_name,step.action_input,reg,NSPACE))
        require(digest(action)==frozen["normalized"], "action mismatch")
        decision = project(row, reg, step, row[slot["arm"]], frozen)
        short = v.get("shortfalls",{})
        if short:
            require(len(short)==1 and decision["target"] in short and decision["refs"]==[3]
                    and decision["basis"]==3 and decision["next_tool"]=="DescribeResource"
                    and decision["next_resource"]=="deployment" and decision["goals"]==["readiness"]
                    and decision["rendered"], "misbound workload")
        receipt = frozen["observation"]
        key = seen.setdefault(receipt,slot["index"]) if receipt else None
        rows.append(dict(index=slot["index"],case=case,rep=slot["rep"],arm=slot["arm"],
                         first_identical=key,observation=receipt,visible=v,projection=decision))
    variants = controls(panel[0],regs[panel[0]["case"]])
    require([k for k,v in variants.items() if v["target"]]
            == ["zero_ready","renamed","positive_target"], "scope or readiness changed")
    require(variants["renamed"]["target"] == "bravo" and
            variants["two_shortfalls"]["discovery_choices"] == 2, "ambiguity or binding")
    past, routes = history119(), routes119()
    # Join existing scores only after all planning. No label or benchmark score enters project().
    for item, frozen in zip(rows,source["rows"],strict=True):
        item["added"] = frozen["added"]
    tools = [x for x in rows if x["observation"]]
    unique = [x for x in tools if x["first_identical"] == x["index"]]
    def counts(group):
        return dict(n=len(group), added=sum(bool(x["added"]) for x in group),
                    shortfall=sum(bool(x["visible"].get("shortfalls")) for x in group),
                    rendered=sum(x["projection"]["rendered"] for x in group),
                    direct=sum(x["projection"]["direct_choice"] for x in group),
                    reasons=Counter(x["projection"]["reason"] for x in group))
    require(len(tools)==38 and len(unique)==25 and len(rows)==40,"incomplete")
    require(all(not any(x["projection"][k] for k in ("fields","facts","candidate_count","hypotheses",
                                                        "questions","gap_rows","direct_choice")) for x in tools),
            "state changed")
    return dict(study=study, source=digest(source), tools=counts(tools), distinct=counts(unique),
                internal=counts([x for x in rows if not x["observation"]]),
                controls=variants, history119=past, routes119=routes, rows=rows)


if __name__ == "__main__":
    with TemporaryDirectory() as tmp:
        print(json.dumps(review(Path(tmp)), sort_keys=True, indent=2))
