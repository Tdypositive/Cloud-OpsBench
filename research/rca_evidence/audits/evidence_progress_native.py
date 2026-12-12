"""Offline native integration check. Scripted SDK, no submit or scoring."""
import json
import os
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / "research/rca_evidence/runtime"))
from native_progress import NO_PROGRESS_INTERVAL


def exercise(case, services):
    from native_treatment import execute
    count = NO_PROGRESS_INTERVAL + 2
    prompts = []
    online = os.environ.get("RCA_NATIVE_STATE_FIXTURE")=="1"

    def create(**request):
        turn = len(prompts)
        prompts.append(request["messages"][-1]["content"])
        if not turn:
            name, args = "GetAlerts", {}
        else:
            name = "GetServiceDependencies"
            args = {"service_name": services[(turn - 1) % len(services)]}
        text = f"Thought: Inspect available context.\nAction: {name}\nAction Input: {json.dumps(args)}"
        choice = SimpleNamespace(message=SimpleNamespace(content=text), finish_reason="stop")
        return SimpleNamespace(id=str(turn), model="offline", choices=[choice], usage=None)

    sdk = SimpleNamespace(chat=SimpleNamespace(completions=SimpleNamespace(create=create)))
    with TemporaryDirectory() as tmp:
        output = Path(tmp) / "probe"
        result = execute(ROOT, case, output, cdea=True, asrs=False,
                         settings=dict(models=count, tools=40, diagnostic_tokens=4096, review_tokens=16384),
                         model="offline", temperature=0, qwen=False, sdk=sdk,stateful_cdea=online)
        ledger = json.loads((output / "ledger.json").read_text())
        reads = [e for e in ledger if e["step"] < 0 and e["tool"] == "GetResources"
                 and e["status"] == "observed"]
        assert len(reads) == 2 and {k for e in reads for k in ("show_labels", "output_wide")
                                   if e["args"].get(k)} == {"show_labels", "output_wide"}, case
        assert len(prompts) == count and result["status"] == "max_steps", case
        assert json.loads((output / "reviews.json").read_text()) == []
        if online:
            questions=next(json.loads(line) for line in prompts[1].splitlines()
                           if line.startswith("[{") and '"location_comparison"' in line)
            network=[q for q in questions if q["goal"]=="explain_network_scope_and_mechanism"]
            refs={e["step"] for e in reads}
            assert network and any(set(r["placement_refs"])==refs
                for q in network for row in q["location_comparison"]["rows"]
                for r in row["related_affected_objects"]), case
        else:
            assert "placement_of:app/" in prompts[1] and "node_comparison" in prompts[1]
        marker = "## CDEA unresolved comparison progress"
        if online:
            from cdea_online_state import PAUSE,verify_delivery
            marker=PAUSE
            verify_delivery(json.loads((output/"trace.json").read_text()),ledger,result,True)
            frame=result["online_evidence"]["frames"][-1]
            assert frame["options"] is not None, frame
            assert frame["remaining_tools"]>0 and frame["remaining_models"]>0, frame
            if frame["options"] or frame["conditional"]:
                marker="## CDEA current investigation options"
                assert PAUSE not in prompts[-1]
                options=next(json.loads(line) for line in prompts[-1].splitlines()
                             if line.startswith("{") and '"admitted_options"' in line)
                assert len(options["admitted_options"])==frame["options"]
                assert bool(options["conditional_comparison_option"])==frame["conditional"]
            else:
                assert frame["mode"]=="pause_unchanged"
                assert "## CDEA current investigation options" not in prompts[-1]
        assert all(marker not in p for p in prompts[:-1])
        assert marker in prompts[-1], (case, result["comparison_progress"])
        assert any(r["state"] == "unchanged_interval" and r["step"] == count-1
                   for r in result["comparison_progress"])
        fresh = {e["args"]["service_name"] for e in ledger if e["step"] > 0
                 and e["tool"] == "GetServiceDependencies" and e["status"] == "observed"}
        return len(fresh),frame["mode"] if online else "legacy"


def main():
    if len(sys.argv) > 1:
        case, names = sys.argv[1:]
        n,mode = exercise(case, json.loads(names))
        print(json.dumps({"fresh_dependency_scopes":n,"mode":mode}))
        return
    from evidence_progress_replay import project
    cohort = Path("boutique/performance")
    checked = []
    modes = []
    for path in sorted((ROOT / "benchmark" / cohort).iterdir()):
        if not (path / "tool_cache.json").is_file() or not project(path)[2]:
            continue
        # Scope fixture requests only to service names displayed by GetAlerts.
        data = json.loads((path / "tool_cache.json").read_text())["GetAlerts:{}"]
        names = sorted({row["name"] for row in data["alerts"] if row["type"] == "Service"})
        # The archived runtime owns process-global imports. Isolate each case.
        out = subprocess.run([sys.executable, __file__, str(cohort / path.name), json.dumps(names)],
                             check=True, stdout=subprocess.PIPE, text=True)
        audit=json.loads(out.stdout.strip().splitlines()[-1])
        checked.append(audit["fresh_dependency_scopes"])
        modes.append(audit["mode"])
    print("Native scripted modes:",modes)
    print("Native scripted CDEA checks:", len(checked), "distinct successful reads per run:", checked)
    assert checked and max(checked) >= NO_PROGRESS_INTERVAL


if __name__ == "__main__":
    main()
