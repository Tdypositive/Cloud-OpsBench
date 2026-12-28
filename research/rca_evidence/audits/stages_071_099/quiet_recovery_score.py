"""Bind prior terminal decisions and compare recovery without promoting invalid JSON."""
from collections import Counter, defaultdict
from pathlib import Path
import json
import os
import sys

from quiet_recovery import REPO, REMINDER, inputs, second, sha, need
from quiet_decision_score import diagnostic, outcome


def classify(reply, row, parser, grade, old=None):
    cell = outcome(reply, row, grade, parser)
    if reply is None:
        return cell
    raw = reply.get("text") or ""
    predictions = None
    if cell["status"] == "invalid":
        cell["diagnostic"] = diagnostic(reply, row, parser, grade)
        if cell["diagnostic"].get("standalone_valid_body"):
            predictions = json.loads(raw)["top_3_predictions"]
    elif cell["status"] in ("right", "wrong"):
        predictions = parser.parse(raw)["action_input"]["top_3_predictions"]
    if predictions:
        cell["rank_scores"] = [[int(g["CA"]),int(g["FA"])] for g in map(grade,predictions)]
        if old:
            obj, cause = "fault_object", "root_cause"
            cell["same_object_as_body"] = predictions[0][obj] == old[0][obj]
            cell["same_cause_as_body"] = predictions[0][cause] == old[0][cause]
            cell["same_ranking_as_body"] = all(
                (a[obj],a[cause]) == (b[obj],b[cause]) for a,b in zip(old,predictions,strict=True))
    return cell


def summarize(paths,bank,replies,parser,judge):
    need([r["prompt_sha256"] for r in replies] == [k for k,_ in bank[:len(replies)]], "Reply order drift")
    slots = {key:i for i,(key,_) in enumerate(bank,1)}
    received = {r["prompt_sha256"]:r for r in replies}
    groups = {x["pair"] for x in paths if x["branch"]=="keep"}
    totals, costs, records = defaultdict(Counter), defaultdict(Counter), []
    by_pair = defaultdict(dict)
    for x in paths:
        row, pair, branch = x["row"], x["pair"], x["branch"]
        def grade(p):
            return judge(row["case"], p)
        before = classify(x["last"],row,parser,grade)
        status = before["status"]
        record = dict(pair=pair,branch=branch,actions=x["actions"],before=status)
        need((status in ("right","wrong")) == (x["plain"] is None), "Unexpected terminal")
        old = None
        if x["actions"][-1] == "bare":
            need(before["diagnostic"].get("standalone_valid_body"),"Unverified JSON")
            record["body_correct"] = before["diagnostic"]["body_first_joint"]
            old = json.loads(x["last"]["text"])["top_3_predictions"]
        by_pair[pair][branch] = record
        totals["prior_"+branch][status] += 1
        for mode, suffix in (("N",""),("R",REMINDER)):
            if x["plain"] is None:
                cell = dict(status=status, carried=True)
            else:
                key = sha(x["plain"]+suffix)
                cell = classify(received.get(key),row,parser,grade,old)
                cell.update(slot=slots[key],carried=False)
                subset = "bare" if old else "selected"
                totals[subset+"_"+mode][cell["status"]] += 1
                for field in ("prompt","output","tokens","reasoning","charged"):
                    costs[mode][field] += cell.get(field,0)
                    costs[subset+"_"+mode][field] += cell.get(field,0)
            record[mode] = cell
            totals[mode+"_"+branch][cell["status"]] += 1
            if branch == "b" and pair in groups:
                totals[mode+"_matched_b"][cell["status"]] += 1
        if old:
            totals["bare_N_to_R"][record["N"]["status"]+"_"+record["R"]["status"]] += 1
        records.append(record)
    for pair, arms in by_pair.items():
        for mode in ("N","R"):
            for a,b in (("a","b"),("b","keep")):
                if a in arms and b in arms:
                    totals[mode+"_"+a+"_to_"+b][arms[a][mode]["status"]+"_"+arms[b][mode]["status"]] += 1
    return dict(totals=totals,costs=costs,paths=records)


def same_case_paths(paths):
    """Check matching at the first tool and convergence of later observations, without labels."""
    rows = [(x["pair"],x["row"]) for x in paths if x["branch"]=="a"]
    def prefix(row):
        return [s for s in row["trace"]["steps"][:row["n"]-1] if s["action_type"]=="tool"]
    matched = []
    for i,(a,left) in enumerate(rows):
        for b,right in rows[i+1:]:
            if left["case"] != right["case"]:
                continue
            u,v = prefix(left),prefix(right)
            need(len(u)==len(v)==3,"Unexpected tool chain")
            def wide(steps):
                return steps[0]["action_input"].get("output_wide","omitted")
            matched.append(dict(pairs=[a,b], decision=[left["n"],right["n"]],
                first_prompt_equal=u[0]["prompt_sha256"]==v[0]["prompt_sha256"],
                first_wide=[wide(u),wide(v)], packet_equal=left["msg"]==right["msg"],
                equal_action=[(x["action_name"],x["action_input"])==(y["action_name"],y["action_input"])
                              for x,y in zip(u,v)],
                equal_observation=[x["observation"]==y["observation"] for x,y in zip(u,v)],
                equal_step_explanation=[x["thought"]==y["thought"] for x,y in zip(u,v)]))
    return matched


def main():
    tmp = Path(os.environ["RUNNER_TEMP"])
    paths,bank,payloads = inputs(tmp/"saved.tar.gz")
    replies,accounting = second.recover(tmp/"event78.tar.gz",os.environ["RUN78"],
        os.environ["PLAN78"],78,bank,payloads)
    sys.path.insert(0,str(REPO/"agents/cloudops_skill_agent"))
    from evaluation import load_ground_truth, prediction_scores
    from runtime.core import OutputParser
    labels = {c:load_ground_truth(REPO/"process-label/boutique"/c[0],c[1])
              for c in {x["row"]["case"] for x in paths}}
    need(len(labels)==8 and all(g.get("fault_object") and g.get("root_cause")
                               for g in labels.values()),"Missing labels")
    result = summarize(paths,bank,replies,OutputParser(),lambda c,p:prediction_scores([p],labels[c]))
    cells = [cell for x in result["paths"] for cell in (x["N"],x["R"]) if not cell["carried"]]
    need(sorted(c["slot"] for c in cells)==list(range(1,13)), "Unexpected shared input")
    if accounting["settled"]==accounting["saved"]:
        need(sum(c.get("charged",0) for c in cells)==accounting["settled_tokens"],"Usage mismatch")
    result["accounting"] = accounting
    result["same_case"] = same_case_paths(paths)
    detail = result.pop("paths")
    for k,v in list(result.items())+[(str(x["pair"])+x["branch"],x) for x in detail]:
        print("RESULT78",k,json.dumps(v,sort_keys=True,separators=(",",":")))


if __name__ == "__main__":
    main()
