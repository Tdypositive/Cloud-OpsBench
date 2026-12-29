"""119.1 and 119.2. Verify the sealed native runs before scoring. Export only numerical audits."""
from contextlib import redirect_stdout
from io import StringIO
import json
from pathlib import Path
import shutil
import sys
from tempfile import TemporaryDirectory
from types import SimpleNamespace as NS

from branch_execution import native_spec
from branch_ledger import DOCS, approval, digest, fold, need, paths
from cdea_supplement import canonical, MARKER
from cdea_quiet_placement import PlacementLedger
from native_treatment import engine, native_module
import quiet_native79_score as old
from integrated94_score import public_actions, ranked, MARKER as GUIDANCE

n = old.n
BATCHES = {
    1: ("62bad749c9b096f308cfe1c56c7205ae82db379626642df0e062c0da56f0b34a", "52548296734"),
    2: ("4fe170ba66062473ac7e956aa092b18590a659fad33611348558f44edf872bb4", "52607415059"),
}
SOURCE = "85fa2e34affb2f7282dd15527e784624a875a749"
ARMS = ("native_baseline", "native_cdea")


def verify(out, control, number=1):
    pid, run = BATCHES[number]
    home = control / paths(DOCS)
    act, opening, doc = [n.read(home/(k+".json")) for k in ("activation","opening","journal")]
    fold(doc, opening, DOCS, act["opening_sha256"])
    a = n.read(home/"approvals"/(pid+".json"))
    plan = n.read(home/"plans"/(pid+".json"))
    study = n.read(out/"frozen-native-plan.json")
    frozen = n.read(control/"research/rca_evidence/experiments/results/PAIRED119.json")["rounds"][number-1]
    need(approval(a, DOCS, pid) == act["authorized_plans"][pid]["approval_sha256"]
         and digest(plan) == a["plan_document_sha256"] and plan["plan_id"] == pid
         and digest(study) == digest(plan["study"]) == digest(frozen["study"])
         and study["plan_id"] == a["study_id"] and tuple(study["arms"]) == ARMS
         and study["code_revision"] == a["source_commit"] == SOURCE, "Plan binding")
    limit, seq, slots = native_spec(n, n.ROOT, study)
    need(slots == a["slots"] and len(slots) == a["calls"] == 480 and limit == 40
         and digest(slots) == frozen["slots_sha256"] and len(set(seq)) == len(seq) == 12, "Schedule")
    events = [e for e in doc["events"] if e["plan"] == pid]
    need(events[0]["approval"] == a and all(e["run"] == run for e in events), "Run binding")
    reserved = {e["index"]:e for e in events if e["kind"] == "reserve"}
    paid = {e["index"]:e for e in events if e["kind"] == "settle"}
    peak = spent = 0
    for e in events:
        if e["kind"] == "reserve":
            spent += a["reserve"]
        if e["kind"] == "settle":
            spent += e["debit"] - a["reserve"]
        peak = max(peak, spent)
    data, bound = {}, set()
    for i, (case, arm) in enumerate(seq):
        path = n.arm_path(out, case, arm)
        rec = n.arm_record(path, case, arm, study)
        need(rec is not None, "Missing run")
        calls = [json.loads(line) for line in (path/"model.jsonl").read_text().splitlines()]
        trace = n.read(path/"trace.json")
        cost = 0
        for j, (step, call) in enumerate(zip(trace["steps"], calls, strict=True)):
            index = i*limit + j
            e, hold = paid[index], reserved[index]
            saved = n.read(out/"receipts"/f"{pid}-{index}.json")
            need(saved["confirmed"] == e and saved["branch"] == DOCS and saved["opening"] == doc["opening"]
                 and e["receipt"] == digest([call["model"],call["response_id"]])
                 and old.billed_tokens(call["usage"]) == e["debit"], "Receipt mismatch")
            payload = dict(model=study["model"], messages=[dict(role="user",content=step["prompt"])],
                           temperature=study["temperature"], max_tokens=study["settings"]["diagnostic_tokens"])
            key = digest([DOCS, run, pid, slots[index], index, payload])
            need(step["prompt"] == call["prompt"] and step["raw_model_output"].strip() == call["text"].strip()
                 and step["prompt"].endswith(old.REMINDER) and hold["slot"] == slots[index]
                 and hold["request"] == e["request"] == key, "Request mismatch")
            bound.add(index)
            cost += e["debit"]
        data[case,arm] = (path, rec, calls, trace, cost)
    need(set(paid) == set(reserved) == bound and sum(e["debit"] for e in paid.values()) == spent
         and peak <= a["batch_cap"] == 5000000, "Settlement mismatch")
    return study, data, dict(requests=len(bound), charged=spent, open=0, peak=peak)


def audit(case, arm, path, trace, rt):
    from evaluation import load_ground_truth, prediction_scores, load_process_annotation, agent_trajectory, evaluate_trajectory
    system, category, name = case.split("/")
    native = native_module(n.ROOT)
    folder = n.ROOT/"benchmark"/case
    ns = str(n.read(folder/"metadata.json").get("namespace") or native.DEFAULT_NAMESPACE[system])
    reg = native.build_tool_registry(native.create_k8s_tools(str(folder), system=native.TOOL_SYSTEM[system],
                                                            fault_category=category))
    labels = n.ROOT/"process-label/boutique"/category
    label, ann = load_ground_truth(labels, name), load_process_annotation(labels, name)
    steps = trace["steps"]
    tools = [s for s in steps if s["action_type"] == "tool"]
    keys = {s["step_id"]:canonical(s["action_name"], s["action_input"], reg, ns) for s in tools}
    tx = arm == ARMS[1]
    obs = n.read(path/"observations.json") if tx else [
        dict(step=s["step_id"], tool=s["action_name"], arguments=s["action_input"],
             observation=s.get("observation"), error=s.get("error")) for s in tools]
    advice = n.read(path/"advice.json") if tx else []
    offers, context = [], []
    for r in advice:
        packet = r["packet"]
        if not packet:
            continue
        i = r["request"]
        context.append(i)
        check = packet.get("check")
        if not check or r["reason"] != "offer":
            continue
        key = canonical(check["tool"], check["arguments"], reg, ns)
        match = next((k for k,v in keys.items() if k >= i and key and key == v), None)
        offers.append(dict(request=i, comparable=key is not None, match=match))
    extras = []
    seen, repeat = set(), []
    for o in obs:
        ref = o["step"]
        key = canonical(o["tool"], o["arguments"], reg, ns)
        if key and key in seen:
            repeat.append(ref)
        if key:
            seen.add(key)
        if ref < 0:
            extras.append(dict(parent=-ref, later=next((i for i,k in keys.items()
                               if i > -ref and key and key == k), None)))
    def snapshot(rows):
        ledger = PlacementLedger(ns, rt.component, rt.component.load_rules())
        history, frames, milestones = [], [], set()
        for o in rows:
            ref = o["step"]
            s = dict(step_id=ref, action_type="tool", action_name=o["tool"], action_input=o["arguments"],
                     observation=o["observation"], error=o["error"], prompt="")
            ledger.append(NS(**s))
            history.append(dict(s, step_id=len(history)+1))
            ev = evaluate_trajectory(ann, agent_trajectory(dict(steps=history)))
            auto = set(ev.established_ids) - set(ev.manual_review_milestones)
            supported = set()
            good = set()
            for c,_ in ledger.evaluated:
                if all(c.conditions.get(k) == "supported" for k in "BM"):
                    supported.add(c.identity)
                    cause, sep, obj = c.identity.partition("@")
                    if sep and prediction_scores([dict(root_cause=cause,fault_object=obj)], label)["JRA"]:
                        good.add(c.identity)
            frames.append(dict(ref=ref, correct_bm=bool(good), other_bm=len(supported-good),
                               new_auto_milestones=len(auto-milestones)))
            milestones = auto
        return frames, milestones
    frames, full = snapshot(obs)
    base, initial = snapshot([o for o in obs if o["step"]>0]) if extras else (frames, full)
    return dict(context=context, offers=offers, auto=extras, repeated=repeat,
                unclassified=sum(k is None for k in keys.values()), frames=frames,
                native_correct_bm=any(r["correct_bm"] for r in base),
                milestone_gain=len(full-initial), milestone_loss=len(initial-full))


def analyze(out, control, number=1):
    pid, run = BATCHES[number]
    study, data, account = verify(out, control, number)
    shutil.copyfile(out/"frozen-native-plan.json", out/"plan.json")
    scored = n.score(n.ROOT, out)
    metrics = {(s["case"],s["arm"]):s["metrics"] for s in scored["per_case_metrics"]}
    need(set(metrics) == set(data), "Scoring coverage")
    rows, pairs = [], {}
    for (c, a), (path, rec, calls, trace, cost) in data.items():
        usage = rec["model_accounting"]
        rows.append(dict(case=c, arm=a, status=rec["status"], metrics=metrics[c,a],
                         calls=len(calls), tools=rec["tools"], extra=rec["automatic_reads"],
                         tokens=usage["total_tokens"], prompt=usage["input_tokens"], output=usage["output_tokens"],
                         debit=cost, seconds=round(rec["elapsed_seconds"],2), actions=public_actions(trace)))
    for group in study["assignments"]:
        c = group["case"]
        a,b = [data[c,arm][3]["steps"] for arm in ARMS]
        diff = old.compare(a,b)
        diff["first_action"] = old.first_difference(*[
            [(s.get("action_type"),s.get("action_name"),s.get("action_input")) for s in seq] for seq in (a,b)])
        diff["first_intervention"] = next((i for i,s in enumerate(b,1) if
            MARKER in s["prompt"] or GUIDANCE in s["prompt"]),None)
        pairs[c] = diff
    try:
        with engine(n.ROOT) as rt:
            for row in rows:
                c,a = row["case"],row["arm"]
                path,rec,calls,trace,cost = data[c,a]
                row["audit"] = audit(c,a,path,trace,rt)
                row["ranks"] = [{k:v for k,v in r.items() if k in ("JRA","CA","FA")} for r in ranked(trace,c)]
    except Exception as exc:
        import traceback
        last = traceback.extract_tb(exc.__traceback__)
        account["secondary_error"] = [type(exc).__name__,[[Path(x.filename).name,x.lineno] for x in last[-4:]]]
    return dict(stage=f"119.{number}", run=run, source=SOURCE, batch=pid, study=study["plan_id"],
                account=account, rows=rows, pairs=pairs, metrics=scored["metrics_on_common_cases"])


def repeat_checks(current, previous, control, result):
    """Compare top picks locally without exposing object names or mechanism text."""
    study, prior, account = verify(previous, control, 1)
    published = n.read(control/"research/rca_evidence/experiments/results/NATIVE119_1.json")
    need(account == published["account"] and published["study"] == study["plan_id"], "First round changed")
    second = n.read(current/"frozen-native-plan.json")
    for first, other in zip(study["assignments"], second["assignments"], strict=True):
        need(first == dict(other, arms=other["arms"][::-1]), "Order reversal")

    def top(path):
        predictions = n.read(path/"result.json").get("predictions") or []
        if not predictions:
            return None
        return tuple(predictions[0].get(k) for k in ("fault_object", "root_cause"))

    same = {}
    for row in result["rows"]:
        case, arm = row["case"], row["arm"]
        before, _, _, trace, _ = prior[case, arm]
        after = n.arm_path(current, case, arm)
        left, right = trace["steps"], n.read(after/"trace.json")["steps"]
        a, b = top(before), top(after)
        for_compare = {"first_raw_difference": old.first_difference(
            [x["raw_model_output"] for x in left], [x["raw_model_output"] for x in right]),
            "first_action_difference": old.first_difference(*[
                [(x.get("action_type"), x.get("action_name"), x.get("action_input")) for x in seq]
                for seq in (left, right)]),
            "initial_prompt_equal": left[0]["prompt"] == right[0]["prompt"],
            "object_equal": a[0] == b[0] if a and b else None,
            "mechanism_equal": a[1] == b[1] if a and b else None}
        row["repeat"] = for_compare
        same.setdefault(case, {})[arm] = b
    for c, picks in same.items():
        a, b = [picks[arm] for arm in ARMS]
        result["pairs"][c]["top_equal"] = a == b if a and b else None


if __name__ == "__main__":
    with TemporaryDirectory() as tmp, redirect_stdout(StringIO()):
        out = old.unpack(Path(sys.argv[1]), Path(tmp))
        control = Path(sys.argv[2])
        number = 2 if len(sys.argv) == 4 else 1
        result = analyze(out, control, number)
        if number == 2:
            first = old.unpack(Path(sys.argv[3]), Path(tmp)/"previous")
            repeat_checks(out, first, control, result)
    for row in result.pop("rows"):
        print("R119", json.dumps(row, separators=(",",":"), sort_keys=True, allow_nan=False))
    print("RESULT119", json.dumps(result, separators=(",",":"), sort_keys=True, allow_nan=False))
