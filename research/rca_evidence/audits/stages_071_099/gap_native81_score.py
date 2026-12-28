"""Phase 81. Read-only, post-run audit of optional recommendations and native actions."""
from contextlib import redirect_stdout
from decimal import Decimal
from io import StringIO
from pathlib import Path
from tempfile import TemporaryDirectory
import json
import os
import re
import shutil

from asrs_creation_certificate import DIMENSIONS, rejection, value
from asrs_quota_context import inventory
from branch_ledger import SELECT, need, paths
from cdea_actions import validated_arguments
from cdea_gap_guidance import MARKER, render, identity, verify
from cdea_node_probe import node_history
from node_event_preflight import Fixture
from native_treatment import execute
from quiet_native79_score import check_run, compare, unpack
from shared_output_protocol import REMINDER
import native_main_experiment as n


def classify(wanted, actual):
    if actual is None:
        return "invalid"
    if wanted == actual:
        return "exact"
    if wanted[0] == actual[0]:
        a, b = json.loads(wanted[1]), json.loads(actual[1])
        keys = ("resource_type", "namespace", "name", "app_name", "service_name", "label_selector")
        if all(a.get(k) == b.get(k) for k in keys):
            return "same_target_other_arguments"
    return "different"


def quota_agreement(previous, raw):
    """Check displayed quota fields only. Do not infer exclusion at admission time."""
    current = inventory(raw)
    if not current:
        return "inventory_unknown"
    matches = set()
    for text in previous:
        for line in text.splitlines():
            if "FailedCreate" not in line:
                continue
            for cause in DIMENSIONS:
                sig = rejection(line, cause)
                if not sig:
                    continue
                dim = sig["dimension"]
                pair = current.get(sig["quota"], {}).get(dim)
                if pair:
                    matches.add([value(v, dim) for v in pair] ==
                                [Decimal(sig[k]) for k in ("used", "hard")])
    if not matches:
        return "no_comparable_event"
    return "displayed_values_agree" if matches == {True} else "disagreement"


def witness(step, entry, previous):
    if not entry or entry["status"] != "observed" or entry.get("error") or step.get("error"):
        return None
    tool, encoded = identity(entry["tool"], entry["args"])
    args = json.loads(encoded)
    kind = args["resource_type"]
    raw = step["observation"]
    if tool == "DescribeResource" and kind in ("nodes", "node"):
        return node_history(raw, args.get("name"))["status"]
    if tool == "DescribeResource" and kind == "replicasets":
        rs = entry["facts"].get("replicasets") or {}
        if rs.get("name") == args.get("name") and (rs.get("owner") or "").startswith("Deployment/"):
            return "deployment_owner"
    if tool == "GetResources" and kind == "resourcequota":
        return quota_agreement(previous, raw)
    if tool == "GetResources" and kind == "endpoints":
        lines = raw.splitlines()
        if lines and lines[0].split()[:2] == ["NAME", "ENDPOINTS"]:
            if any(len(t) >= 2 and t[1] == "<none>" for t in map(str.split, lines[1:])):
                return "empty_backend_row_only"
    return None


def decisions(advice, steps, canonical):
    opportunities = []
    for row in advice:
        if row["reason"] not in ("offer", "reuse"):
            continue
        i = row["request"]
        packet = row["packet"]
        act = next((s for s in steps[i-1:] if s["action_type"] in ("submit", "tool")), None)
        item = dict(request=i, kind=row["reason"], goals=packet.get("goals", []),
                    pending=packet.get("other_open_goals", []), refs=packet["refs"],
                    next=act["step_id"] if act else None)
        if row["reason"] == "offer":
            check = packet["check"]
            target = canonical(check["tool"], check["arguments"])
            need(target is not None, "Invalid registered offer")
            item.update(tool=target[0], resource=json.loads(target[1])["resource_type"])
            if not act or act["action_type"] == "submit":
                item["match"] = "submit" if act else "end"
            else:
                item["match"] = classify(target, canonical(act["action_name"], act["action_input"]))
        opportunities.append(item)
    return opportunities


def audit(case, trace, advice, entries):
    from evaluation import load_process_annotation, evaluate_trajectory, agent_trajectory
    from tools.cloudops import build_tool_registry, create_k8s_tools
    system, cat, name = case.split("/")
    ann = load_process_annotation(n.ROOT/"process-label"/system/cat, name)
    reg = build_tool_registry(create_k8s_tools(str(n.ROOT/"benchmark"/case),
                                              system=system, fault_category=cat))
    def canonical(tool, args):
        normal = validated_arguments(tool, args, reg, trace["metadata"]["namespace"])
        return identity(tool, normal) if normal is not None else None

    steps = trace["steps"]
    ledger = {e["step"]:e for e in entries}
    effects = {r["effect"]["receipt"]:r["effect"] for r in advice if r.get("effect")}
    history, established, tools = [], set(), []
    for i, step in enumerate(steps, 1):
        if step["action_type"] != "tool":
            continue
        hit = set(evaluate_trajectory(ann, agent_trajectory(dict(steps=steps[:i]))).established)
        e = ledger.get(i)
        ok = bool(e and e["status"] == "observed" and not e.get("error") and not step.get("error"))
        effect = effects.get(i, {})
        # Report only the dimension and direction. No object names, prompt or reasoning.
        changes = sorted(x["condition"] + "=" + x["after"] for x in effect.get("attributed", []))
        tools.append(dict(step=i, observed=ok, witness=witness(step, e, history),
                          effect=effect.get("outcome"), changes=changes,
                          added=sorted(hit-established)))
        if ok:
            history.append(step["observation"])
        established = hit
    return dict(opportunities=decisions(advice, steps, canonical), receipts=tools,
                carry=[r["request"] for r in advice if r["reason"] == "carry"])


def scripted_tail(case, study, trace, records):
    """Exploratory snapshot reachability. Only an outstanding offer at submission.
    Discard the final response and never score a prediction on this synthetic path.
    """
    from evaluation import load_process_annotation, evaluate_trajectory, agent_trajectory
    if not records or trace["steps"][-1]["action_type"] != "submit":
        return []
    system, cat, name = case.split("/")
    ann = load_process_annotation(n.ROOT/"process-label"/system/cat, name)
    prefix = trace["steps"][:-1]
    responses = [s["raw_model_output"] for s in prefix]
    findings = []
    seen = set()
    for _ in range(2):
        packet = records[-1].get("packet") or {}
        if "check" not in packet:
            break
        check = packet["check"]
        signature = identity(check["tool"], check["arguments"])
        if signature in seen or len(responses)+2 > study["settings"]["models"]:
            break
        seen.add(signature)
        responses.append("Thought: Inspect the proposed observation.\nAction: " +
                         check["tool"] + "\nAction Input: " + json.dumps(check["arguments"]))
        # The saved terminal answer only ends the fixture. It is never evaluated here.
        fixture = Fixture(responses + [trace["steps"][-1]["raw_model_output"]])
        with TemporaryDirectory() as tmp:
            path = Path(tmp)/"explore"
            execute(n.ROOT, case, path, cdea=True, asrs=False, settings=study["settings"],
                    model=study["model"], temperature=study["temperature"], qwen=False, sdk=fixture,
                    shared_output_protocol=True, gap_guidance=True)
            projected = n.read(path/"trace.json")
            records = n.read(path/"advice.json")
            ledger = n.read(path/"ledger.json")
            verify(projected, ledger, records)
            steps = projected["steps"][:-1]
            step = steps[-1]
            need(all(a[k] == b[k] for a, b in zip(steps[:-1], prefix, strict=True)
                     for k in a if k not in ("tool_latency", "model_latency"))
                 and step["action_type"] == "tool"
                 and identity(step["action_name"], step["action_input"]) == signature,
                 "Synthetic prefix mismatch")
            info = audit(case, projected, records, ledger)["receipts"][-1]
            m = evaluate_trajectory(ann, agent_trajectory(dict(steps=steps)))
            findings.append(dict(goals=packet["goals"], resource=json.loads(signature[1])["resource_type"],
                                 MC=m.milestone_coverage, EOC=m.evidence_order_coverage,
                                 ECR=int(m.process_complete), EE=m.evidence_efficiency, **info))
            prefix = steps
            if not info["observed"]:
                break
    return findings


def replay(case, arm, study, trace):
    """Hold all response texts fixed. Only the baseline receives hypothetical notices."""
    steps = trace["steps"]
    with TemporaryDirectory() as d, redirect_stdout(StringIO()):
        path = Path(d)/"fixed"
        offline = Fixture([s["raw_model_output"] for s in steps])
        execute(n.ROOT, case, path, cdea=True, asrs=False, settings=study["settings"],
                model=study["model"], temperature=study["temperature"], qwen=False, sdk=offline,
                shared_output_protocol=True, gap_guidance=True)
        replayed = n.read(path/"trace.json")
        played = replayed["steps"]
        advice = n.read(path/"advice.json")
        entries = n.read(path/"ledger.json")
        verify(replayed, entries, advice)
        packets = {r["request"]:render(r["packet"]) for r in advice if r.get("packet")}
        need(len(played) == offline.calls == len(steps), "Replay horizon drift")
        for i, (source, dest) in enumerate(zip(steps, played), 1):
            extra = packets.get(i, "") if arm == "native_baseline" else ""
            need(source["prompt"][:-len(REMINDER)] + extra + REMINDER == dest["prompt"]
                 and all(source.get(k) == dest.get(k) for k in
                         ("step_id", "raw_model_output", "action_type", "action_name", "action_input",
                          "observation", "error")), "Fixed response drift")
        return dict(hypothetical=arm=="native_baseline", positions=sorted(packets),
                    exploratory_tail=scripted_tail(case, study, replayed, advice),
                    **audit(case, trace, advice, entries))


def trajectory(where,rec,calls,trace,cost):
    steps = trace["steps"]
    need(rec["automatic_reads"] == 0, "Unexpected automatic action")
    if (where/"advice.json").exists():
        verify(trace, n.read(where/"ledger.json"), n.read(where/"advice.json"))
    else:
        need(not any(MARKER in s["prompt"] for s in steps), "Unexpected notice")
    previews=[]
    for step in steps:
        args=step.get("action_input") or {}
        item=dict(step=step["step_id"],kind=step["action_type"],action=step.get("action_name"),
                  error=bool(step.get("error")),notice=MARKER in step["prompt"],
                  event_in_input="NodeNotSchedulable" in step["prompt"],
                  event_in_response="NodeNotSchedulable" in (step.get("raw_model_output") or ""))
        if step["action_type"]=="tool":
            item.update(resource=args.get("resource_type"),wide=args.get("output_wide"))
        previews.append(item)
    use=rec["model_accounting"]
    return dict(status=rec["status"],stop=trace["stop_reason"],steps=previews,
                tools=rec["tools"],reads=rec["automatic_reads"],calls=len(calls),
                seconds=round(n.read(where/"execution.json")["elapsed_seconds"],2),
                prompt=use["input_tokens"],output=use["output_tokens"],tokens=use["total_tokens"],debit=cost)


def main(root):
    repo=Path(os.environ["GITHUB_WORKSPACE"])/"report"
    out=unpack(Path(os.environ["RUNNER_TEMP"])/"native81.tar.gz",root)
    study,seq,data,account=check_run(out,repo/paths(SELECT),os.environ["PLAN81"],os.environ["RUN81"],phase=81)
    rows={}
    for case,arm in seq:
        if (case,arm) not in data:
            continue
        row=trajectory(*data[case,arm])
        rows[case,arm]=row
    print("ACCOUNT81",json.dumps(account))
    pairs={}
    for case in [x["case"] for x in study["assignments"]]:
        if all((case,a) in data for a in study["arms"]):
            pairs[case]=compare(*[data[case,a][3]["steps"] for a in study["arms"]])
    shutil.copyfile(out/"frozen-native-plan.json",out/"plan.json")
    with redirect_stdout(StringIO()):
        scores=n.score(n.ROOT,out)
    from evaluation import extract_final_answer_payload, load_ground_truth, prediction_scores
    from runtime.contracts import root_cause_list_str
    allowed=set(re.findall(r"(?m)^- ([a-z_0-9]+) ",root_cause_list_str))
    need(len(scores["per_case_metrics"])==len(rows),"Official results missing")
    for line in scores["per_case_metrics"]:
        case,arm=line["case"],line["arm"]
        _,cat,name=case.split("/")
        row=rows[case,arm]
        row["metrics"]=line["metrics"]
        gt=load_ground_truth(n.ROOT/"process-label/boutique"/cat,name)
        payload,_=extract_final_answer_payload(data[case,arm][3])
        preds=(payload or {}).get("top_3_predictions",[])
        row["ranks"]=[dict(cause=p["root_cause"] if p["root_cause"] in allowed else "other",
                           **prediction_scores([p],gt)) for p in preds]
        print("ROW81",case,arm,json.dumps(row,separators=(",",":")))
    for case,pair in pairs.items():
        print("PAIR81",case,json.dumps(pair))
    print("OFFICIAL81",json.dumps(scores["metrics_on_common_cases"]))
    for (case,arm),(_,_,_,trace,_) in data.items():
        print("REPLAY81",case,arm,json.dumps(replay(case,arm,study,trace)))


if __name__=="__main__":
    with TemporaryDirectory() as d:
        main(Path(d))
