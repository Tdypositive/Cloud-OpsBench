"""Reconstruct only the observed prefix. Never infer a changed live submission."""
from collections import Counter
from hashlib import sha256
import json
from pathlib import Path
import sys
from types import SimpleNamespace

ROOT=Path(__file__).resolve().parents[3]
sys.path.insert(0,str(ROOT/"research/rca_evidence/runtime"))
from adapters import engine
from cdea_online_state import OnlineLedger
from asrs_snapshot import evaluate_snapshot_candidates


def run(root):
    plan=json.loads((root/"plan.json").read_text())
    total=Counter()
    effects=Counter()
    native_effects=Counter()
    automatic_effects=Counter()
    yield_prefixes=0
    from adaptive_intervention import decide, layered_decide
    layered_prefixes=Counter()
    with engine(ROOT) as rt:
        rules=rt.component.load_rules()
        for a in plan["assignments"]:
            for arm in a["arms"]:
                if not plan["arm_flags"][arm]["cdea"]:
                    continue
                path=root/a["case"]/arm
                meta=json.loads((path/"trace.json").read_text())["metadata"]
                ledger=OnlineLedger(meta["namespace"],rt.component,rules)
                expected=json.loads((path/"ledger.json").read_text())
                records=json.loads((path/"observations.json").read_text())
                for o,e in zip(records,expected,strict=True):
                    assert sha256(o["observation"].encode()).hexdigest()==e["observation_sha256"]
                    ledger.append(SimpleNamespace(step_id=o["step"],action_name=o["tool"],
                        action_input=o["arguments"],observation=o["observation"],error=o["error"]))
                    assert ledger.entries[-1]==e
                    action=ledger.actions[-1]
                    outcome=action["effect"]["outcome"]
                    effects[outcome]+=1
                    (native_effects if e["step"]>0 else automatic_effects)[outcome]+=1
                    if e["step"]>0:
                        step=SimpleNamespace(step_id=e["step"],action_type="tool",error=o["error"])
                        yield_prefixes+=int(decide(ledger,[step])["mode"]=="yield")
                        layer=layered_decide(ledger,[step])
                        if layer["mode"]=="yield":
                            layered_prefixes[layer["tier"]]+=1
                    assert ledger.state["E"]==[r["step"] for r in ledger.entries]
                    for row in ledger.state["Q"].values():
                        for finding in row["conditions"].values():
                            for key in ("positive","negative","source_conflicts"):
                                assert set(finding[key])<=set(ledger.state["E"])
                baseline=evaluate_snapshot_candidates(ledger,[],rt.component,rules,observable=True)
                assert ledger.evaluated==baseline
                s=ledger.state
                counts=Counter(a["delta"]["kind"] for a in s["A"])
                total.update(counts)
                print(json.dumps({"arm":arm,"case":a["case"],"reads":len(records),"outcomes":counts,
                    "candidates":len(s["H"]),"relations":len(s["R"]),"gaps":len(s["G"]),
                    "signal_count":sum("retransmission" in f for f in s["F"])}))
    assert sum(effects.values())==sum(total.values())==sum(native_effects.values())+sum(automatic_effects.values())
    print(json.dumps(dict(verified_receipts=sum(total.values()),observed_deltas=total,model_requests=0)))
    print(json.dumps(dict(receipt_effect_audit=True,native_effects=native_effects,automatic_effects=automatic_effects,
        hypothetical_immediate_native_yield_prefixes=yield_prefixes,changed_trajectory_estimated=False,model_requests=0)))
    print(json.dumps(dict(layered_prefix_audit=True,eligible_native_prefixes=layered_prefixes,
        assumes_no_prior_yield=True,semantic_proposals_available=False,changed_trajectory_estimated=False)))


if __name__=="__main__":
    run(Path(sys.argv[1]))
