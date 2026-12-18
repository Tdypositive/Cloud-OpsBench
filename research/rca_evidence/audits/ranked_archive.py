"""Read frozen development outputs only. Rank 0 means outside the final three.
No identification of latent model preferences from unstructured prose.
"""
from collections import Counter
from hashlib import sha256
import json
from pathlib import Path
import re
import sys
import tarfile

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / "agents/cloudops_skill_agent"))
from evaluation import prediction_scores, load_ground_truth

ARMS = ("native_baseline", "native_cdea")
FORKS = {"50050648336", "50051604001", "50283428121"}


def rank(rows, gt):
    assert len(rows) == 3 and [p["rank"] for p in rows] == [1, 2, 3]
    return next((i for i, p in enumerate(rows, 1) if prediction_scores([p], gt)["JRA"]), 0)


def records(path):
    with tarfile.open(path) as archive:
        files = {m.name: m for m in archive if m.isfile()}
        def read(name):
            return json.load(archive.extractfile(files[name]))
        if "archive-manifest.json" in files:
            manifest = read("archive-manifest.json")["sha256"]
            assert set(manifest) == set(files) - {"archive-manifest.json"}
            for name, digest in manifest.items():
                assert sha256(archive.extractfile(files[name]).read()).hexdigest() == digest
        plans = [n for n in files if n == "plan.json" or n.endswith("/plan.json")]
        assert len(plans) == 1
        plan = read(plans[0])
        prefix = plans[0][:-len("plan.json")]
        for item in plan["assignments"]:
            case = item["case"]
            assert re.fullmatch("boutique/[a-z_]+/[0-9]+", case)
            arms = {}
            for arm in ARMS:
                if arm not in item["arms"]:
                    continue
                base = prefix + case + "/" + arm + "/"
                result = read(base+"result.json")
                trace = read(base+"trace.json")
                if result["status"] != "accept":
                    print("INCOMPLETE", path.parent.name, case, arm)
                    continue
                predictions = result["predictions"]
                assert predictions == json.loads(trace["final_answer"])["top_3_predictions"]
                _, family, number = case.split("/")
                gt = load_ground_truth(ROOT/"process-label/boutique"/family, number)
                h = gt["root_cause"] + "@" + gt["fault_object"]
                online = result.get("online_evidence") or {}
                state = online.get("state", {})
                frames = online.get("semantic_shadow", {}).get("frames", [])
                explicit = [f["step"] for f in frames if any(
                    prediction_scores([dict(root_cause=p["mechanism"],fault_object=p["object"])],gt)["JRA"]
                    for p in f.get("proposals", []))]
                seen = [s["step_id"] for s in trace["steps"] if h in s.get("prompt","")]
                arms[arm] = dict(rank=rank(predictions, gt), steps=len(trace["steps"]),
                    exact_prompt_steps=seen, exact_proposal_steps=explicit, shadow_frames=len(frames),
                    final_tracked=h in state.get("H", {}) if state else None,
                    top=prediction_scores(predictions,gt), first=predictions[0])
            yield case, arms


def main(folder):
    pairs = Counter()
    cases = set()
    completed = 0
    for path in sorted(folder.glob("*/trace.tar")):
        run = path.parent.name
        try:
            entries = list(records(path))
        except Exception as exc:
            import traceback
            print("FAILED_RUN", run, type(exc).__name__, traceback.extract_tb(exc.__traceback__)[-1].lineno, flush=True)
            continue
        completed += 1
        for case, arms in entries:
            if "native_cdea" not in arms:
                continue
            c = arms["native_cdea"]
            b = arms.get("native_baseline")
            kind = "SUFFIX" if run in FORKS else "PAIR" if b else "SINGLE"
            print(kind, run, case, b["rank"] if b else "-", c["rank"],
                  json.dumps({k:v for k,v in c.items() if k not in ("first","rank")}), flush=True)
            if kind != "PAIR":
                continue
            cases.add(case)
            pairs["pairs"] += 1
            for key, test in [("top1", lambda r:r==1),("top3",bool)]:
                x, y = test(b["rank"]), test(c["rank"])
                pairs[key+"_"+("both" if x and y else "gain" if y else "loss" if x else "neither")] += 1
            pairs["same_first"] += prediction_scores([b["first"]],c["first"])["JRA"]
    print("TOTAL",len(cases),json.dumps(pairs,sort_keys=True))
    assert completed == 14


if __name__ == "__main__":
    main(Path(sys.argv[1]))
