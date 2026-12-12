"""Audit historical native response compatibility, without inventing citations."""
from collections import Counter
import json
from pathlib import Path
import sys

ROOT=Path(__file__).resolve().parents[3]
sys.path.insert(0,str(ROOT/"agents/cloudops_skill_agent"))
from runtime.core import OutputParser
MARKER="Evidence-Proposals: "


def run(root):
    plan=json.loads((root/"plan.json").read_text())
    total=Counter()
    for a in plan["assignments"]:
        for arm in a["arms"]:
            if not plan["arm_flags"][arm]["cdea"]:
                continue
            trace=json.loads((root/a["case"]/arm/"trace.json").read_text())
            total["trajectories"]+=1
            for s in trace["steps"]:
                total["responses"]+=1
                p=OutputParser().parse(s.get("raw_model_output") or "")
                if p["type"]!="tool":
                    total["native_unparsed"]+=1
                    continue
                thought=p.get("thought")
                if not thought:
                    total["no_parsed_thought"]+=1
                elif any(l.startswith(MARKER) for l in thought.splitlines()):
                    # Old archives have no shadow capture. Do not presume that
                    # end-of-run receipts were visible at this decision.
                    total["explicit_blocks_prefix_unverified"]+=1
                else:
                    total["legacy_free_text"]+=1
    assert total["responses"]==sum(total[k] for k in ("native_unparsed","no_parsed_thought","explicit_blocks_prefix_unverified","legacy_free_text"))
    print(json.dumps(dict(total,provider_requests=0,semantic_correctness_measured=False)))


if __name__=="__main__":
    run(Path(sys.argv[1]))
