"""Paired offline decisions only. No labels, live requests or submission changes."""
from collections import Counter
from contextlib import redirect_stdout
from io import StringIO
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest.mock import patch

from adapters import REPO,engine
from knowledge_path_audit import histories,restore
from score_frozen_gates import freeze,owner_probe
from advisor_plan import candidate_choices
from cdea import advice_decision
from cdea_mechanism_context import mechanism_pool
from cdea_online_state import OnlineLedger
from native_cdea_acquisition import NativeCDEA
from source_reachability import opened


def choose(planned,ledger,state):
    if not planned:
        return None
    question,checks,_=planned
    pool,_=mechanism_pool(checks,None)
    result=advice_decision(question,pool,None,contrast_ledger=ledger,candidate_state=state)
    return next((c for c in pool if c.signature==result["selected"]),None)


def main():
    with TemporaryDirectory() as folder,engine(REPO) as rt:
        from tools.cloudops import create_k8s_tools,build_tool_registry
        root=Path(folder)
        baseline=freeze(root,rt)
        restore(root/"data",include=lambda p:p.name=="plan.json")
        rules=rt.component.load_rules()
        stats=Counter()
        registry=build_tool_registry(create_k8s_tools(str(root),system="boutique"))
        for ns,steps in histories(root/"data",Counter()):
            ledger=OnlineLedger(ns,rt.component,rules)
            agent=NativeCDEA(ledger,None,registry,rt.component,rules)
            for step in steps:
                if step["action_type"]!="tool":
                    continue
                ledger.append(SimpleNamespace(**step))
                stats["prefixes"]+=1
                plan,_=agent._plan()
                new=choose(plan,ledger,ledger.state)
                with patch("candidate_action_value.receipt_continuation",return_value=None):
                    prior=choose(plan,ledger,ledger.state)
                    with patch("cdea_service_parameters.parameter_input",return_value=None):
                        old=choose(agent._plan()[0],ledger,ledger.state)
                stats["offered"]+=new is not None
                stats["feedback_changed"]+=prior!=new
                stats["mapping_changed"]+=old!=prior
                stats["changed"]+=old!=new

        def inspect(r,ledger,reg,evaluate,rows,action,gate):
            # Compare the same draft prefixes after the existing owner read,
            # then follow only a changed validator offer in an isolated copy.
            from copy import deepcopy
            from asrs_snapshot import evaluate_snapshot_candidates
            from dependency_chain_audit import follow
            original=deepcopy(ledger)
            with patch("cdea_service_parameters.parameter_input",return_value=None):
                follow(r,ledger,reg,evaluate,rows,action,gate)
            if not any(row[0]=="CheckServiceConnectivity" for row in r["reads"]):
                return
            def refreshed():
                return evaluate_snapshot_candidates(original,r["draft"],rt.component,rules,observable=True)
            candidate=dict(r)
            follow(candidate,original,reg,refreshed,rows,action,gate)
            stats["joint_changed"]+=candidate["reads"]!=r["reads"]
            stats["joint_accepted"]+=candidate["accepted"]
            stats["joint_extra_reads"]+=len(candidate["reads"])-len(r["reads"])
            assert candidate["reads"][-1][:3]==["CheckServiceConnectivity","","observed"]
            assert candidate["reads"][-1][3]==r["reads"][-1][3]
            # Reconstruct the same pre-TCP state without borrowing the new Service read.
            from evidence_ledger import EvidenceLedger
            copy=EvidenceLedger(ledger.namespace)
            for step in ledger.steps:
                if step.step_id<0 and step.action_name=="CheckServiceConnectivity":
                    break
                copy.append(deepcopy(step))
            def get():
                evaluated=evaluate_snapshot_candidates(copy,r["draft"],rt.component,rules,observable=True)
                return choose(candidate_choices(evaluated,copy,reg,None),copy,None)
            with patch("cdea_service_parameters.parameter_input",return_value=None):
                old=get()
            if not old or old.tool!="CheckServiceConnectivity":
                return
            stats["mapped_trials"]+=1
            for i in range(2):
                check=get()
                if not check:
                    break
                assert not check.condition_groups and not check.decision_groups
                with redirect_stdout(StringIO()):
                    raw=reg[check.tool]._run(**check.arguments)
                if check.tool=="CheckServiceConnectivity":
                    a=check.arguments
                    stats["port_changed"]+=a["port"]!=old.arguments["port"]
                    lead=evaluate_snapshot_candidates(copy,r["draft"],rt.component,rules,observable=True)[0][1]
                    ip=lead["probe_context"]["port_effect_candidates"][0]["pod_ip"]
                    stats["mapped_open"]+=opened(raw,a["service_name"],ip,a["port"])
                    break
                assert check.tool=="DescribeResource" and check.arguments["resource_type"]=="services"
                copy.append(SimpleNamespace(step_id=min(e["step"] for e in copy.entries)-1,
                            action_name=check.tool,action_input=check.arguments,observation=raw,error=None))
                stats["service_reads"]+=1
        owner_probe(root,rt,baseline,follow=inspect)
        print("SCORE",json.dumps(stats,sort_keys=True))
        assert stats["prefixes"]==576
        assert stats["joint_changed"]==stats["joint_extra_reads"]==1
        assert stats["mapped_open"]==stats["port_changed"]==stats["service_reads"]==1


if __name__=="__main__":
    main()
