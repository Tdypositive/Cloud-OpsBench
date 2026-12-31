"""128: prefix-only Pod provenance audit. No action interception, no model or tool execution."""
import ast
from collections import Counter
import csv
from hashlib import sha256
import json
from pathlib import Path
import re
from tempfile import TemporaryDirectory
from types import SimpleNamespace as NS

import use127 as u
import offers124 as prev
from harness.hooks import HarnessHooks
from cdea_actions import select_check
from cdea_workload_checks import annotate
from cdea_supplement import Supplements

require = u.require
# Human review of NEXT output, not a classifier. Pinned to immutable traces, step of read.
REACTION = {
    ("1024f6a14", 11): "retract_list_claim",
    ("8080e3bfc", 8): "maintain_list_claim",
    ("8080e3bfc", 10): "maintain_list_claim",
    ("bd6b3cedd", 6): "retract_list_claim",
    ("8dc108936", 9): "retract_list_claim",
    ("a99f6ab5f", 9): "question_name_keep_running",
    ("0adf5b9c0", 10): "maintain_list_claim",
    ("53e1155cf", 8): "question_name_keep_running",
    ("1f34be06e", 10): "retract_list_claim",
    ("e0e664ff4", 11): "question_name_keep_running",
}


def pod(a):
    return a.get("resource_type") in ("pod", "pods", "po")


def named(s):
    a = s["action_input"] or {}
    return (s["action_type"] == "tool" and s["action_name"] in ("GetResources", "DescribeResource")
            and pod(a) and a.get("name"))


def field(raw, label):
    found = re.findall(r"^" + re.escape(label) + r":[ \t]+(\S+)[ \t]*$", raw, re.M)
    return found[0] if len(found) == 1 else None


def table(raw, name):
    lines = [r.split() for r in raw.splitlines() if r.strip()]
    if not lines or lines[0][:3] != ["NAME", "READY", "STATUS"]:
        return None
    rows = [r for r in lines[1:] if r[0] == name]
    if len(rows) == 1 and len(rows[0]) >= 3 and re.fullmatch(r"\d+/\d+", rows[0][1]):
        return rows[0][1:3]


def classify(raw, name, ns):
    if field(raw, "Name") == name and field(raw, "Namespace") == ns:
        return "detail"
    if raw.startswith("Error from server (NotFound):") and '"' + name + '"' in raw:
        return "missing"
    return "other"


def source(prefix, prompt, name, ns):
    """Visible Pod rows and details only. Other resources, prose and errors cannot attest status."""
    refs, states, errors = [], [], []
    for x in prefix:
        a, raw = x["action_input"] or {}, x["observation"] or ""
        if (not named_tool(x) or x["error"] or not pod(a) or a.get("namespace") != ns
                or not raw or raw not in prompt):
            continue
        row = table(raw, name) if x["action_name"] == "GetResources" else None
        if a.get("name") and a["name"] != name:
            continue
        kind = classify(raw, name, ns)
        if row or kind == "detail":
            refs.append(x["step_id"])
            states.append(row if row else [None, field(raw, "Status")])
        elif kind == "missing":
            errors.append(x["step_id"])
    return dict(source_steps=refs, states=states, prior_misses=errors,
                literal=bool(re.search(r"(?<![\w.-])" + re.escape(name) + r"(?![\w.-])", prompt)))


def named_tool(x):
    return x["action_type"] == "tool" and x["action_name"] in ("GetResources", "DescribeResource")


def owner(raw, name, ns, kind):
    if classify(raw, name, ns) == "detail":
        link = field(raw, "Controlled By")
        if link and link.startswith(kind + "/"):
            return link.split("/", 1)[1]


def chain(raw, name, ns, rs_raw):
    rs = owner(raw, name, ns, "ReplicaSet")
    return owner(rs_raw, rs, ns, "Deployment") if rs else None


def synthetic():
    name, ns = "a-1", "dev"
    header = "NAME READY STATUS\n"
    row = header + "a-1 0/1 Running\na-10 1/1 Running"
    detail = "Name: a-1\nNamespace: dev\nStatus: Running\nControlled By: ReplicaSet/b-1"
    rs = "Name: b-1\nNamespace: dev\nControlled By: Deployment/c"
    err = 'Error from server (NotFound): pods "a-1" not found'

    def view(raw, space=ns, kind="pods", shown=True):
        x = dict(action_input=dict(namespace=space, resource_type=kind), action_name="GetResources",
                 action_type="tool", step_id=1, observation=raw, error=None)
        return source([x], raw if shown else "", name, ns)

    tests = dict(other_receipt=view(detail)["source_steps"] == [1],
                 same_name_other_scope=not view(row, "other")["source_steps"],
                 same_name_service=not view(row, kind="services")["source_steps"],
                 normal=view(header+"a-1 1/1 Running")["states"] == [["1/1", "Running"]],
                 not_ready=view(row)["states"] == [["0/1", "Running"]],
                 prefix=not view(header+"a-10 1/1 Running")["source_steps"],
                 reversed_rows=view(header+"a-10 1/1 Running\na-1 0/1 Running") == view(row),
                 duplicate=not view(row+"\na-1 1/1 Pending")["source_steps"],
                 hidden=not view(row, shown=False)["source_steps"],
                 error_only=view(err)["prior_misses"] == [1] and not view(err)["source_steps"],
                 different_stem=chain(detail, name, ns, rs) == "c",
                 missing_edge=chain(detail, name, ns, "") is None,
                 wrong_rs=chain(detail, name, ns, rs.replace("b-1", "a-1")) is None,
                 wrong_scope=chain(detail, name, ns, rs.replace("dev", "prod")) is None)
    require(all(tests.values()), "synthetic scope")
    return tests


def gate(prefix, tool, args, registry):
    ledger = u.audit.EvidenceLedger(args["namespace"])
    for x in prefix:
        if x["action_type"] == "tool":
            ledger.append(NS(**x))
    # Isolate the actual gate with inert, distinct predictions. This does not generate a proposal.
    checks = [dict(tool=tool, arguments=args, basis=e["step"], supports="object observed",
                   challenges="object missing") for e in ledger.entries]
    return bool(select_check(checks, ledger, registry)[0])


def inspect_read(seq, i, prompt, registry):
    s = seq[i]
    a, tool, raw = s["action_input"], s["action_name"], s["observation"]
    name, ns = a["name"], a["namespace"]
    require(name in s["raw_model_output"], "action name")
    require(HarnessHooks().before_action(None, tool, dict(a)) == (tool, a), "native hook")
    prefix = seq[:i]
    row = source(prefix, prompt, name, ns)
    row.update(step=i+1, tool=tool, proposal_gate=gate(prefix, tool, a, registry))
    # Unblind returned details only after prefix tests.
    row.update(result=classify(raw, name, ns), rs_edge=bool(owner(raw, name, ns, "ReplicaSet")),
               daemon_edge=bool(owner(raw, name, ns, "DaemonSet")))
    require(row["result"] != "other", "unexpected response")
    if row["result"] == "detail":
        # Keep the original outcome fixed while removing the attesting steps from the source set.
        remaining = [x for x in prefix if x["step_id"] not in row["source_steps"]]
        require(not source(remaining, prompt, name, ns)["source_steps"], "ablation")
        row["contains_NotFound"] = "NotFound" in raw
    return row


def zero_step(seq, term):
    for x in seq:
        a, raw = x["action_input"] or {}, x["observation"] or ""
        if (not named_tool(x) or a.get("namespace") != "boutique" or x["error"]
                or a.get("resource_type") not in ("deployment", "deployments")):
            continue
        if (table_deployment(raw, term) or
                (classify(raw, term, "boutique") == "detail" and
                 re.search(r"^Replicas:\s+[1-9]\d* desired .*? 0 total \| 0 available ", raw, re.M))):
            return x["step_id"]


def table_deployment(raw, term):
    lines = [r.split() for r in raw.splitlines() if r.strip()]
    return (lines and lines[0][:4] == ["NAME", "READY", "UP-TO-DATE", "AVAILABLE"]
            and any(len(r) >= 4 and r[0] == term and re.fullmatch(r"0/[1-9]\d*", r[1])
                    and r[3] == "0" for r in lines[1:]))


def replay(key, seq, rendered, registry):
    """Project today's v3 on the historical native sequence, never feed replay notices to a model."""
    n, term = u.CLAIMS[key]
    u.claim(key, seq, rendered, [{"ref": s["step_id"]} for s in seq if u.kind(s)])
    inventories = [x for x in seq[:n-1] if named_tool(x) and pod(x["action_input"])]
    require(all(term not in x["observation"] and x["observation"] in rendered[n-1][1]
                for x in inventories), "other Pod source")
    require(not any(term in line and re.search(r"running|ready", line, re.I)
                    for x in seq[:n-1] for line in (x["observation"] or "").splitlines()), "status source")
    ac = NS(ledger=u.audit.PlacementLedger("boutique"), records=[], registry=registry)
    ac.ledger.gap_history = prev.OnlineGapHistory()
    history, offers, misses = [], [], []
    for i, s in enumerate(seq):
        notice = u.audit.advance(ac, history, address=True)
        if notice:
            packet = ac.records[-1]["packet"]
            check = packet.get("check") or {}
            if ("coverage" in packet["goals"] and check.get("tool") == "GetResources"
                    and check["arguments"] == dict(namespace="boutique", resource_type="deployments")):
                offers.append(i+1)
        item = NS(**s, prompt=notice)
        history.append(item)
        if item.action_type != "tool":
            continue
        prev.observe(ac, item)
        if named(s) and item.observation.startswith("Error from server (NotFound):"):
            require(rendered[i+1] and u.ContextBuilder._format_step(item) in rendered[i+1][1], "error delivery")
            note = any(r["ref"] == i+1 and r["code"] == "missing_name" for r in annotate(ac.ledger))
            plan = Supplements().plan(ac, item, "", u.ContextBuilder._format_step)
            nxt = seq[i+1]
            misses.append(dict(step=i+1, ledger=ac.ledger.entries[-1]["status"], missing_name=note,
                               supplement=plan["reason"], reaction=REACTION[key, i+1],
                               next_kind=nxt["action_input"]["resource_type"]))
    for m in misses:
        record, = [r for r in ac.records if r["request"] == m["step"]+1]
        m["next_advice"] = record["reason"]
        require(not record["packet"], "unexpected notice")
    require(offers and offers[0] < n and all(m["step"] > n for m in misses), "order")
    return dict(trace=key, claim=n, pod_reads_before=len(inventories), original_render=rendered[n-1][0],
                projected_coverage=offers, zero_available=zero_step(seq, term), misses=misses)


def summary(reads):
    c = Counter()
    for r in reads:
        c[r["result"]] += 1
        c["gate_"+str(r["proposal_gate"])+"_"+r["result"]] += 1
        c["source_"+str(bool(r["source_steps"]))+"_"+r["result"]] += 1
        c["literal_"+str(r["literal"])+"_"+r["result"]] += 1
        c["earlier_miss"] += bool(r["prior_misses"])
        c["rs_edge"] += r["rs_edge"]
        c["daemon_edge"] += r["daemon_edge"]
        c["running_zero_ready"] += r["states"][-1:] == [["0/1", "Running"]]
        c["NotFound_in_detail"] += r.get("contains_NotFound", False)
        if r["states"]:
            c["shown_"+str(r["states"][-1][1])] += 1
    return c


# Other runs of the same cases, not matched interventions. Labels describe explicit output only.
PEERS = {"836ab551e": "says_logs_reads_controllers",
         "188f61de7": "empty_selector_considers_alternatives",
         "53d3b0d5e": "check_expected_replicas"}


def peers(paths, builders):
    targets = {}
    for k, (_, term) in u.CLAIMS.items():
        case = u.case(paths[k])
        require(targets.setdefault(case, term) == term, "case target")
    result, unavailable = [], Counter()
    for key, p in paths.items():
        if key in u.CLAIMS or "boutique_scheduling_lab" in str(p):
            continue
        seq = u.read(p).get("steps")
        journal = u.logs(p.with_name("model.jsonl"))
        links = seq and u.align(seq, journal)
        if not links or not all(journal[j]["model"] == "qwen3.8-flash" for j in links):
            continue
        if key == "1012a95d4":
            unavailable["case_unknown_before_matching"] += 1
            continue
        cid = u.case(p)
        if cid not in targets:
            continue
        try:
            rendered = list(u.reconstruct(p, u.read(p), builders))
        except IndexError:
            require(key == "dde0135ed", "unexpected invalid references")
            unavailable["routing_reference"] += 1
            continue
        if not all(rendered):
            unavailable["incomplete_render"] += 1
            continue
        n = zero_step(seq, targets[cid])
        require(n and seq[n-1]["action_name"] == "GetResources", "peer read")
        prompt = rendered[n-1][1]
        same = []
        for k in u.CLAIMS:
            if u.case(paths[k]) == cid:
                first = u.read(paths[k])["steps"][0]
                if all(seq[0][a] == first[a] for a in ("action_name", "action_input", "observation")):
                    same.append(k)
        require(same, "no same opening")
        result.append(dict(trace=key, case=cid, same_opening=sorted(same), zero_available=n,
                           list_advice='"suggested_check": {"tool": "GetResources", "arguments": '
                           '{"namespace": "boutique", "resource_type": "deployments"}' in prompt,
                           stated_reason=PEERS[key]))
    require(set(PEERS) == {r["trace"] for r in result}, "peer sample")
    return result, unavailable


def coverage119(tr):
    for i, s in enumerate(tr["steps"]):
        if "## Open evidence checks" not in s["prompt"]:
            continue
        packet = json.loads(s["prompt"].split("## Open evidence checks\n")[-1].splitlines()[0])
        if "coverage" not in packet.get("goals", []):
            continue
        check = packet["check"]
        require(check["tool"] == "GetResources" and check["arguments"] ==
                dict(namespace="boutique", resource_type="deployments"), "coverage target")
        yield dict(case=tr["case"], arm=tr["arm"], round=tr["round"], request=i+1,
                   chosen=s["action_name"], resource=(s["action_input"] or {}).get("resource_type"),
                   deployment_lists=[dict(step=t["step_id"], exact=t["action_input"] == check["arguments"])
                                     for t in tr["steps"][i:] if t["action_name"] == check["tool"] and
                                     {k: v for k, v in t["action_input"].items() if k != "output_wide"}
                                     == check["arguments"]])


def run(tmp):
    tree = ast.parse((u.STUDY/"runtime/native_treatment.py").read_bytes())
    cls, = [x for x in ast.walk(tree) if isinstance(x, ast.ClassDef) and x.name == "AcquisitionOnly"]
    require(ast.unparse(cls.bases[0]) == "HarnessHooks" and
            not any(getattr(x, "name", None) == "before_action" for x in cls.body), "hook changed")
    with (u.STUDY/"exposure_inventory.csv").open(encoding="utf8") as f:
        allowed = {r["id"] for r in csv.DictReader(f) if r["system"] == "boutique" and r["role"] == "development"}
    with u.patch.object(u.cloudops, "KubernetesTools"):
        registry = u.cloudops.build_tool_registry(u.cloudops.create_k8s_tools(str(u.AGENT), system="boutique"))
    prev.restore_helpers(tmp)
    u.restore(tmp, include=lambda p: p.name in {"trace.json", "model.jsonl", "result.json",
                                                "summary.json", "advice.json", "routing.json"})
    builders = u.context()
    reads, claims, control, counts = [], [], [], Counter()
    paths = {}
    for p in sorted(tmp.rglob("trace.json")):
        seq = (v := u.read(p)).get("steps") or []
        counts["archives"] += 1
        counts["nonempty"] += bool(seq)
        key = sha256(p.read_bytes()).hexdigest()[:9]
        if seq:
            require(key not in paths, "duplicate trace")
            paths[key] = p
        indexes = [i for i, s in enumerate(seq) if named(s)]
        counts["named_traces"] += bool(indexes)
        counts["named_calls"] += len(indexes)
        if not indexes and key not in u.CLAIMS:
            continue
        journal = u.logs(p.with_name("model.jsonl"))
        links = u.align(seq, journal)
        if not links:
            counts["unaligned_calls"] += len(indexes)
            continue
        selected = [i for i in indexes if journal[links[i]]["model"] == "qwen3.8-flash"]
        counts["other_model_calls"] += len(indexes)-len(selected)
        if "boutique_scheduling_lab" in str(p):
            counts["lab_calls"] += len(selected)
            continue
        if not selected and key not in u.CLAIMS:
            continue
        cid = u.case(p)
        require(v["system_name"] == "boutique" and sha256(cid.encode()).hexdigest()[:20] in allowed, "split")
        rendered = list(u.reconstruct(p, v, builders))
        for i in selected:
            require(rendered[i], "prompt hash")
            prompt = rendered[i][1]
            row = inspect_read(seq, i, prompt, registry)
            for ref in row["source_steps"] + row["prior_misses"]:
                require(u.ContextBuilder._format_step(NS(**seq[ref-1])) in prompt, "source not visible")
            reads.append(dict(trace=key, case=cid, **row))
        if key in u.CLAIMS:
            require(all(rendered) and all(journal[j]["model"] == "qwen3.8-flash" for j in links), "claim prompt")
            claims.append(dict(case=cid, **replay(key, seq, rendered, registry)))
    counts.update(traces=len({r["trace"] for r in reads}), cases=len({r["case"] for r in reads}), reads=len(reads))
    require(len(claims) == len(u.CLAIMS) and {x["trace"] for x in claims} == set(u.CLAIMS), "claims")
    require({(r["trace"], r["step"]) for r in reads if r["result"] == "missing"} == set(REACTION), "misses")
    other, excluded = peers(paths, builders)
    coverage = []
    for tr in u.audit.records():
        coverage.extend(coverage119(tr))
        for i, s in enumerate(tr["steps"]):
            if named(s):
                require("## CDEA supplemental tool receipts" not in s["prompt"], "extra source")
                row = inspect_read(tr["steps"], i, s["prompt"], registry)
                control.append(dict(case=tr["case"], arm=tr["arm"], round=tr["round"], **row))
    require((len(reads), len(control), len(coverage)) == (128, 17, 3), "audit population")
    return dict(counts=counts, historical=summary(reads), reads=reads, claims=claims,
                same_case=other, incomplete_peers=excluded, coverage119=coverage,
                stage119=summary(control), control=control, synthetic=synthetic())


if __name__ == "__main__":
    with TemporaryDirectory() as directory:
        print(json.dumps(run(Path(directory)), sort_keys=True, indent=2, ensure_ascii=False))
