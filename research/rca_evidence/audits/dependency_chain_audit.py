"""Replay existing planner after a validated owner read. No model or policy edits."""
from collections import Counter
from contextlib import redirect_stdout
from hashlib import sha256
from io import StringIO
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace

from adapters import REPO,engine
from score_frozen_gates import freeze,owner_probe,restore,locate,verify
from observation_helpers import action_key
from snapshot_read_plan import snapshot_read_plan
from asrs_bounded import graded_decide


def mechanism(identity):
    return identity.partition("@")[0]


def coverage(rows):
    """All nodes including cordoned ones, only explicitly captured predicates."""
    from asrs_placement_sets import minimal_covers
    from asrs_relations import assess_relations
    lead,info=rows[0]
    scope=info.get("captured_placement_predicates")
    if not scope:
        return None
    nodes=set(scope["nodes"])
    blocked={k:set(v) for k,v in scope["blocked"].items()}
    assert nodes and all(v<=nodes for v in blocked.values())
    primary=mechanism(lead.identity)
    if primary not in blocked:
        return None
    masks=Counter(tuple(sorted(k for k,v in blocked.items() if node in v)) for node in nodes)
    return dict(masks=sorted(masks.items()),covers=minimal_covers(nodes,blocked),
                full=blocked[primary]==nodes,
                relations=sorted(set(a.reason for a in assess_relations(rows,lead,info)
                                     if a.witness)))


def profile(rows,gate):
    lead,info=rows[0]
    domain=info.get("placement_domain",{})
    view=gate.get("observable_competition",{})
    return dict(lead=mechanism(lead.identity),events=info.get("event_counts"),
        nodes=len(domain.get("nodes",[])),cordoned=len(domain.get("cordoned_nodes",[])),
        covers=info.get("placement_sets",{}).get("minimal_observed_covers"),
        rivals=[[mechanism(c.identity),"".join(c.conditions[k].value[0] for k in "BMLX")]
                for c,_ in rows[1:]],
        blocking=[mechanism(x) for x in view.get("positive_or_unassessed_read_rivals",[])],
        pending=[mechanism(x) for x in view.get("pending_discriminative_reads",[])],
        certificate=bool(gate.get("bounded_certificate")))


def follow(r,ledger,registry,evaluate,rows,action,gate):
    if gate["terminal_status"]=="provisionally_resolved":
        r["profile"]=profile(rows,gate)
    r["coverage"]=coverage(rows)
    r["reads"]=[]
    while gate["decision"]=="continue" and action is not None:
        tool,args=action["tool"],action["arguments"]
        assert action_key(tool,args) not in ledger.attempted
        with redirect_stdout(StringIO()):
            raw=registry[tool]._run(**args)
        ledger.append(SimpleNamespace(step_id=-2-len(r["reads"]),action_name=tool,
                      action_input=args,observation=str(raw),error=None))
        rows=evaluate()
        lead,info=rows[0]
        assert lead.identity==r["top"]
        plan,action=snapshot_read_plan(rows,r["top"],ledger,registry,ledger.attempted,None,"cdea",
            investigate_competitors=True,include_material_rivals=True,multi_candidate=True,
            include_semantic_sources=True,material_only=True)
        gate=graded_decide(rows,proposed=r["top"],format_valid=True,next_action=action,
                           competition=plan.get("competition_gaps"),observable=True)
        r["reads"].append([tool,args.get("resource_type",""),ledger.entries[-1]["status"],
                     "".join(lead.conditions[k].value[0] for k in "BMLX"),gate["terminal_status"]])
    r["final"]=gate["terminal_status"]
    r["accepted"]=gate["decision"]=="accept"


def main():
    with TemporaryDirectory() as folder,engine(REPO) as rt:
        root=Path(folder)
        baseline=freeze(root,rt)
        restore(root/"data",include=lambda p:p.name=="plan.json")
        result=owner_probe(root,rt,baseline,follow=follow)
        records=json.loads(result)
        prior=[{k:v for k,v in r.items() if k not in {"reads","profile","accepted","final","coverage"}} for r in records]
        digest=sha256(json.dumps(prior,sort_keys=True,ensure_ascii=False).encode()).hexdigest()
        assert digest=="02a05bfc334fa7afec1a1949ead2d7564efc958592a4678b0bfce493b9e50bfb",digest
        print("FROZEN",sha256(result).hexdigest(),flush=True)
        from evaluation import load_ground_truth,prediction_scores
        count=Counter()
        independent=set()
        groups={}
        def tally(group,case,correct):
            stat,ids=groups.setdefault(group,(Counter(),set()))
            stat["n"]+=1
            stat["correct"]+=correct
            ids.add(case)
        for r in records:
            if "reads" not in r:
                continue
            path=root/"data"/r["path"]
            case=locate(path)
            assert verify(path,case)=="exact_receipt"
            gt=load_ground_truth(REPO/"process-label/boutique"/case[0],case[1])
            correct=int(prediction_scores(r["draft"],gt)["JRA"])
            count["owner"]+=1
            count["additional_reads"]+=len(r["reads"])
            count["new_accept"]+=bool(r["reads"]) and r["accepted"]
            count["wrong_accept"]+=r["accepted"] and not correct
            if r["reads"]:
                tally("continued",case,correct)
                print("OUTCOME",r["validator"],r["final"],len(r["reads"]),correct)
                if r["accepted"]:
                    tally("new_accept",case,correct)
            if r["after"]=="uuuu":
                if r["accepted"]:
                    tally("chain_accept",case,correct)
                if r["reads"] and r["reads"][0][4].startswith("resolved_"):
                    tally("chain_first_accept",case,correct)
                count["unchanged_after_owner"]+=1
                independent.add(case)
                print("CHAIN",r["validator"],correct,json.dumps(r["reads"],separators=(",",":")))
            if "profile" in r:
                count["provisional"]+=1
                tally("provisional",case,correct)
                print("MASK",correct,json.dumps(r["coverage"],sort_keys=True))
            if r["coverage"]:
                tally("all_nodes" if r["coverage"]["full"] else "partial_nodes",case,correct)
        for group,(stat,ids) in sorted(groups.items()):
            print("GROUP",group,stat["n"],stat["correct"],len(ids))
        assert (count["owner"],count["unchanged_after_owner"],count["provisional"])==(69,22,7)
        print("SCORE",json.dumps(dict(count,distinct_chain_cases=len(independent))))


if __name__=="__main__":
    main()
