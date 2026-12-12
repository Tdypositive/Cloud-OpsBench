"""Fixed-prefix, label-free projection verification on archived tool receipts."""
from collections import Counter
from hashlib import sha256
import json
from pathlib import Path
import sys
from types import SimpleNamespace as NS

ROOT=Path(__file__).resolve().parents[3]
sys.path.insert(0,str(ROOT/"research/rca_evidence/runtime"))
from adapters import engine
from cdea_online_state import OnlineLedger
from cdea_diagnostic_goals import diagnostic_questions
from cdea_scope_comparison import scope_comparison


def read(path):
    return json.loads(path.read_text())


def run(root):
    plan=read(root/"plan.json")
    totals=Counter()
    with engine(ROOT) as rt:
        rules=rt.component.load_rules()
        for a in plan["assignments"]:
            for arm in a["arms"]:
                if not plan["arm_flags"][arm]["cdea"]:
                    continue
                path=root/a["case"]/arm
                ledger=OnlineLedger(read(path/"trace.json")["metadata"]["namespace"],rt.component,rules)
                records=read(path/"observations.json")
                original=read(path/"ledger.json")
                counts=Counter()
                for e,o in zip(original,records,strict=True):
                    assert sha256(o["observation"].encode()).hexdigest()==e["observation_sha256"]
                    ledger.append(NS(step_id=o["step"],action_name=o["tool"],action_input=o["arguments"],
                                     observation=o["observation"],error=o["error"]))
                    assert ledger.entries[-1]==e
                    counts["verified_receipts"]+=1
                    state=ledger.state
                    for q in diagnostic_questions(ledger):
                        if q["goal"]!="explain_network_scope_and_mechanism":
                            continue
                        before=json.dumps(q,sort_keys=True)
                        new=scope_comparison(q,state["V"])
                        assert json.dumps(q,sort_keys=True)==before
                        c=new["location_comparison"]
                        nodes=q["node_comparison"]["origins"]
                        assert {r["location"] for r in c["rows"]}==set(nodes)
                        expected={app for app in q["latency_scopes"] if not q["placement"]["app_nodes"].get(app)}
                        assert set(c["unresolved_affected_objects"])==expected
                        for row in c["rows"]:
                            n=row["location"]
                            direct="tcp_retransmission" in nodes[n]
                            assert bool(row["observed_here"])==direct
                            assert {x["app"] for x in row["related_affected_objects"]}=={
                                v.partition(":")[2] for v in nodes[n] if v.startswith("placement_of:")}
                            for cause,v in row["independent_candidate_verdicts"].items():
                                assert v==state["V"].get(cause+"@"+n,{k:"unknown" for k in "BMLX"})
                            for item in row["related_affected_objects"]:
                                assert n in q["placement"]["app_nodes"][item["app"]]
                                assert set(item["alert_refs"]+item["placement_refs"])<=set(state["E"])
                        counts["network_prefixes"]+=1
                        counts["unresolved_placement_prefixes"]+=bool(expected)
                        counts["multiple_location_prefixes"]+=len(c["rows"])>1
                        counts["different_signal_and_placement_origins"]+=any(
                            r["observed_here"] and not r["related_affected_objects"] for r in c["rows"]) and any(
                            r["related_affected_objects"] and not r["observed_here"] for r in c["rows"])
                totals.update(counts)
                print(json.dumps(dict(case=a["case"],counts=counts)))
    assert totals["verified_receipts"]>0 and totals["multiple_location_prefixes"]>0
    print(json.dumps(dict(scope_projection_replay_complete=True,counts=totals,provider_requests=0,
                          changed_trajectory_estimated=False,labels_accessed=False)))


if __name__=="__main__":
    run(Path(sys.argv[1]))
