"""Replay real historical tool prefixes without model calls. Join labels after actions."""
from prefix_horizon import REPO, stage, engine, read, tool_steps
from collections import Counter
from contextlib import redirect_stdout
from io import StringIO
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from cdea_quiet_placement import PlacementLedger, advance, node_history
from native_cdea_acquisition import NativeCDEA
from native_treatment import ChargedNativeTools

def main():
    rows=[]
    with TemporaryDirectory() as d, redirect_stdout(StringIO()):
        _,records=stage(Path(d))
        with engine(REPO) as rt:
            from tools.cloudops import create_k8s_tools,build_tool_registry
            from runtime.core import ToolExecutor
            rules=rt.component.load_rules()
            for r in records:
                case=r[1]
                ledger=PlacementLedger(read(r[0])["metadata"]["namespace"],rt.component,rules)
                reg=build_tool_registry(create_k8s_tools(str(REPO/'benchmark/boutique'/case[0]/case[1]),system='boutique',fault_category=case[0]))
                tools=ChargedNativeTools(ToolExecutor(reg),40)
                acq=NativeCDEA(ledger,tools,reg,rt.component,rules)
                notices=[]
                for s in tool_steps(r):
                    step=SimpleNamespace(**s)
                    ledger.append(step)
                    if advance(acq,[step],40):
                        notices.append(step.step_id)
                transitions=[]
                for entry in ledger.entries:
                    if entry["step"]<0 and entry["args"].get("resource_type") in ("node","nodes"):
                        transitions.append(node_history(ledger.raw(entry["step"]),entry["args"]["name"])["status"])
                rows.append(dict(case=case,auto=tools.calls,notices=notices,transitions=transitions))
            from evaluation import load_ground_truth,prediction_scores
            for r,row in zip(records,rows,strict=True):
                case=row["case"]
                label=load_ground_truth(REPO/'process-label/boutique'/case[0],case[1])
                row.update(truth=label['root_cause'],draft_correct=bool(prediction_scores([r[3][0]],label)['JRA']))
    def summary(items):
        return dict(traces=len(items),cases=len({tuple(row["case"]) for row in items}),
                    original_correct=sum(row["draft_correct"] for row in items),
                    reads=sum(row["auto"] for row in items),
                    deliveries=sum(len(row["notices"]) for row in items),
                    transitions=dict(Counter(t for row in items for t in row["transitions"])))
    print(json.dumps(dict(all=summary(rows),
          no_read=summary([r for r in rows if not r["auto"]]),
          silent_after_read=summary([r for r in rows if r["auto"] and not r["notices"]]),
          delivered=summary([r for r in rows if r["notices"]]),
          posthoc_affected_mechanisms=dict(Counter(r["truth"] for r in rows if r["auto"]))),
          sort_keys=True,indent=2))
if __name__=="__main__":
    main()
