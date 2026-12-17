"""Offline native parser/feedback integration. Scripted replies, no label access."""
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace as NS

from native_baseline import ROOT
from native_feedback import REPAIR_MARKER, FORMAT_MARKER
from native_treatment import execute


def main():
    # Exposed development fixture only. The candidate target comes from
    # the observed endpoint inventory. No scoring or actual model request.
    case = "boutique/service/53"
    rows = json.loads((ROOT / "golden-trajectory" / case / "path1.json").read_bytes())["diagnostic_trace"]
    table, = [r["output"] for r in rows if isinstance(r.get("output"), str)
              and r["output"].split()[:3] == ["NAME", "ENDPOINTS", "AGE"]]
    app, = [line.split()[0] for line in table.splitlines()[1:] if line.split()[1] == "<none>"]
    draft = dict(key_evidence_summary="Controlled proposal for a parser test.",
                 top_3_predictions=[dict(rank=i, fault_object="app/"+app, root_cause=cause)
                                    for i, cause in enumerate(("service_port_mapping_mismatch",
                                        "service_protocol_mismatch", "service_selector_mismatch"), 1)])
    actions = [("GetResources", dict(namespace="boutique", resource_type=kind))
               for kind in ("pods", "endpoints")]
    actions += [("GetAppYAML", dict(app_name=app)), ("Submit", draft)]
    prompts = []

    def completion(**kw):
        prompt = kw["messages"][0]["content"]
        i = len(prompts)
        prompts.append(prompt)
        if i < len(actions):
            name, args = actions[i]
            text = "Thought: Check this observation.\nAction: "+name+"\nAction Input: "+json.dumps(args)
        else:
            text = "Thought: Deliberately malformed input.\nAction: Submit\nAction Input: {"
        return NS(choices=[NS(message=NS(content=text), finish_reason="stop")],
                  usage=NS(prompt_tokens=10, completion_tokens=5,
                           model_dump=lambda **_: dict(prompt_tokens=10, completion_tokens=5)),
                  model="fixture", id="fixture")

    with TemporaryDirectory() as tmp:
        out = Path(tmp)/"run"
        sdk = NS(chat=NS(completions=NS(create=completion)))
        result = execute(ROOT, case, out, cdea=True, asrs=True,
                         settings=dict(tools=20, models=7, diagnostic_tokens=2048, review_tokens=2048),
                         model="fixture", temperature=0, qwen=True, sdk=sdk,
                         shared_output_protocol=True, stateful_cdea=True, best_effort=True,
                         adaptive_review=True, joint_review=True, bounded_code_review=True,
                         selective_review=True)
        events = json.loads((out/"reviews.json").read_bytes())
        trace = json.loads((out/"trace.json").read_bytes())
        print("REDRAFT", len(prompts), result["status"], [e.get("review_phase") for e in events],
              [(s["action_type"], str(s.get("error"))[:46]) for s in trace["steps"]],
              [REPAIR_MARKER in p for p in prompts], flush=True)
        assert len(events) == 1 and events[0]["review_phase"] == "deferred_qualified_alternative"
        assert len(prompts) == 7 and result["status"] != "accept" and not result["predictions"]
        # A held Submit becomes the internal ReviewSubmission step. It must
        # never survive as a terminal submit or be reissued by the reminder.
        assert [s["action_type"] for s in trace["steps"]] == ["tool"]*3 + ["internal"] + ["invalid"]*3
        assert trace["steps"][3]["action_name"] == "ReviewSubmission"
        assert events[0]["draft"] == draft and events[0]["round"] == trace["steps"][3]["step_id"]
        first = json.JSONDecoder().raw_decode(prompts[4].split("## ASRS diagnostic feedback\n")[1])[0]
        retry = json.JSONDecoder().raw_decode(prompts[5].split(REPAIR_MARKER+"\n")[1])[0]
        assert first["qualified_candidate"] == retry["prior_qualified_candidate"]
        assert FORMAT_MARKER in prompts[5] and REPAIR_MARKER not in prompts[6]
        assert sum(REPAIR_MARKER in p for p in prompts) == 1


if __name__ == "__main__":
    main()
