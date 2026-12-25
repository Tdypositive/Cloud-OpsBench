"""Read-only lineage of the six touched inputs. Emit roles, never raw identifiers."""
from collections import Counter, defaultdict
from contextlib import redirect_stdout
from io import StringIO
from pathlib import Path
from types import SimpleNamespace
from tempfile import TemporaryDirectory
import json

from adapters import REPO, engine
from archive_review_pairs import identity, journal, read
import blind_event_coverage as census
import review_candidate_gap as gap
from blind_event_evidence import receipt, orders
from blind_node_review import before_read, dump
from blind_three_arm import parse, prompts, payload
from blind_three_continuation import main
from branch_ledger import digest, need
from asrs_scheduling import CAUSES


def kind(name):
    head, sep, tail = name.partition("/")
    return head if sep and tail and head in ("node","app","pod","namespace","service") else "other"


def node_match(obj, name):
    if obj == "node/"+name:
        return "typed"
    return "bare" if obj == name else "no"


def flag(rows, proposal):
    key = proposal["root_cause"]+"@"+proposal["fault_object"]
    for c, info in rows:
        if c.identity == key:
            return [str(c.conditions[k].value) for k in "BMLX"] + [info.get("reason", "-")]
    return None


def describe(p, row, draft, added, judge):
    obj, mechanism = identity(p)
    return dict(kind=kind(obj), node=node_match(obj, row["focus"]),
                mechanism=mechanism if mechanism in CAUSES else "other",
                lead_object=obj == row["lead"]["fault_object"],
                correct=judge(row["case"], p), rank=next((i for i,q in enumerate(draft,1)
                    if identity(q)==identity(p)), None), added=identity(p)==added,
                group=any(p["id"] in g for g in row["audit"].groups))


def tool(entry):
    resource = entry["args"].get("resource_type")
    return [entry["tool"], resource, entry["status"]]


def rebuild(trace, n, draft, rt, rules, registry, row):
    ledger = gap.OnlineLedger(trace["metadata"]["namespace"], rt.component, rules)
    for step in trace["steps"][:n-1]:
        if step["action_type"] == "tool":
            ledger.append(SimpleNamespace(**step))
    original = len(ledger.entries)
    rows, gate, action = gap.plan(ledger, registry, draft)
    initial = rows
    stages = [gate["decision"]]
    while action and gate["decision"] == "continue":
        gap.read_once(ledger, registry, action)
        rows, gate, action = gap.plan(ledger, registry, draft)
        stages.append(gate["decision"])
    offer = None if gate["decision"] == "accept" else census.opportunity(ledger, registry)
    if not offer or offer["node"] != row["focus"]:
        return
    target = gap.scoped_hypothesis(ledger.evaluated, offer["scope"], gap.CORDON)
    prior, _ = gap.packet_view(ledger, trace["question"], draft)
    base, expanded = before_read(trace["question"], prior["observations"], draft, target)
    if expanded != dict(row["body"], observations=row["body"]["observations"][:-1]):
        return
    raw, entry = gap.read_once(ledger, registry, offer["wire"])
    state = census.status(raw, offer["node"])
    body, _ = census.event_body(expanded, offer["node"], raw, state)
    need(body == row["body"], "Event or prompt drift")
    need(identity(draft[0]) == identity(row["lead"]), "First choice drift")
    extra = set(map(identity, expanded["candidates"])) - set(map(identity, base["candidates"]))
    need(not extra or extra == {identity(target)}, "Unexpected expansion")
    after = gap.candidate_view(ledger, draft)
    return ledger, original, initial, rows, after, stages, next(iter(extra), None)


def summarize(row, block, texts, judge, bound, draft, trace, n, registry):
    ledger, original, initial, before, after, stages, added = bound
    ids = {p["id"]: p for p in row["body"]["candidates"]}
    alias = {k: i for i,k in enumerate(ids,1)}
    result = dict(steps=len(trace["steps"]), first_submission=n, native_tools=original,
                  native=[tool(e) for e in ledger.entries[:original]],
                  later_actions=[s["action_type"] for s in trace["steps"][n:]],
                  replay=[tool(e) for e in ledger.entries[original:]], gates=stages,
                  event=orders(row["body"]["observations"][-1])[-1]["state"]
                        if orders(row["body"]["observations"][-1]) else "empty")
    refs = row["body"]["observations"][:-1]
    refmap = {receipt(v): i for i,v in enumerate(refs,1)}
    grouped = [g for g in row["audit"].groups]
    result["minimal"] = sorted([sorted(refmap[x] for x in opt)
        for g in grouped for opt in row["audit"].options[g]
        if not any(v < opt for v in row["audit"].options[g])])
    result["visible"] = [[v["tool"], v["arguments"].get("resource_type"),
                          len(v["spans"])] for v in refs]
    result["candidates"] = {}
    for k,p in ids.items():
        item = describe(p, row, draft, added, judge)
        item["states"] = [flag(rows,p) for rows in (initial,before,after)]
        # Feed each alternative as proposed, retaining all other alternatives as rivals.
        _, gate, _ = gap.plan(ledger, registry, [p]+[q for q in ids.values() if q!=p])
        item["shadow"] = gate["decision"]
        result["candidates"][alias[k]] = item
    for r,arm,key,pid in block:
        need(digest(payload(prompts(r["body"],r["focus"])[arm]))==pid, "Prompt changed")
        if key not in texts:
            result[arm] = None
            continue
        answer = json.loads(texts[key])
        parsed = parse(row, arm, texts[key])
        need(parsed["status"]=="selected", "Unexpected non-choice")
        pick = alias[parsed["choice"]]
        if arm == "C":
            claim = answer["joint"]
            result[arm] = dict(pick=pick, members=[alias[x] for x in claim["members"]],
                               sources=[refmap[x] for x in claim["sources"]],
                               direction=parsed["direction"], joint=parsed["joint"])
        else:
            result[arm] = dict(pick=pick, cited=[i for i,v in enumerate(row["body"]["observations"],1)
                if any(s["id"] in answer["evidence_ids"] for s in v["spans"])])
    return result


def audit(slots, replies, judge):
    from tools.cloudops import create_k8s_tools, build_tool_registry
    from knowledge_path_audit import histories
    from score_frozen_gates import locate
    texts = {r["prompt_sha256"]:r["text"] for r in replies}
    need(len(texts)==16, "Wrong panel")
    rows = {s[0]["case"]:(i//3+1, s[0], slots[i:i+3]) for i,s in enumerate(slots[:18]) if i%3==0}
    need(len(rows)==6, "Unexpected prefix overlap")
    results = defaultdict(list)
    with TemporaryDirectory() as d, engine(REPO) as rt, redirect_stdout(StringIO()):
        root = Path(d)
        gap.restore(root, include=lambda p:p.name in {"model.jsonl","trace.json","result.json","plan.json",
                                                     "reviews.json","submission_reviews.json","review.jsonl"})
        rules = rt.component.load_rules()
        candidates = []
        for path, _, steps in histories(root, Counter(), include_path=True):
            case = locate(path)
            if case not in rows:
                continue
            n = next((i for i,s in enumerate(steps,1) if s["action_type"]=="submit"), None)
            if n:
                draft = steps[n-1]["action_input"].get("top_3_predictions")
                if draft:
                    candidates.append((case,path,n,draft,"aligned"))
        for rec in gap.collect(root):
            case = tuple(rec["case"])
            if case in rows:
                candidates.append((case,root/rec["path"],rec["n"],rec["draft"],rec["kind"]))
        seen = {}
        for case,path,n,draft,source in candidates:
            i,row,block = rows[case]
            trace = read(path)
            calls = journal(path.with_name("model.jsonl"))
            rid = calls[n-1]["response_id"]
            if rid in seen:
                if source not in seen[rid]["source"]:
                    seen[rid]["source"].append(source)
                continue
            registry = build_tool_registry(create_k8s_tools(str(REPO/"benchmark/boutique"/case[0]/case[1]),
                                                system="boutique", fault_category=case[0]))
            bound = rebuild(trace, n, draft, rt, rules, registry, row)
            if bound is None:
                continue
            value = summarize(row,block,texts,judge,bound,draft,trace,n,registry)
            value.update(source=[source], model_calls=len(calls))
            seen[rid] = value
            results[i].append(value)
    for i in range(1,7):
        print("AUDIT70 block"+str(i), dump(results[i]))


if __name__ == "__main__":
    main(supplement=audit)
