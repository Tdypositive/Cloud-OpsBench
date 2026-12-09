"""Keep eligibility inventories separate from actual case exposure."""

import json
import re

from run_new_batch import previous_cases


CASE_PATTERN = re.compile(r"\bboutique(?:/|_|\\+)([a-z_]+?)(?:/|_|\\+)(\d+)\b")
INVENTORY_FIELDS = {"eligible", "eligible_cases", "eligible_by_stratum", "candidate_pool", "population"}


def prior_exposure(study, current):
    exposed = previous_cases()
    for root in (study, study.parent / "cloudopsbench_path_audit"):
        for glob in ("*.py", "*.md", "*plan.json", "manifest.json"):
            for path in root.rglob(glob):
                if path.name == "CASE_PATHS.md" or current in path.parents:
                    continue
                text = path.read_text(encoding="utf-8", errors="replace")
                if path.suffix == ".json":
                    doc = json.loads(text)
                    if isinstance(doc, dict):
                        pool = doc.get("pool")
                        case_list = isinstance(pool, list) and all(isinstance(x, str) for x in pool)
                        groups = isinstance(pool, dict) and all(isinstance(col, list)
                            and all(isinstance(x, str) for x in col) for col in pool.values())
                        inventory = (case_list or groups) and ("case" in doc or "jobs" in doc)
                        skip = INVENTORY_FIELDS | ({"pool"} if inventory else set())
                        text = json.dumps({k: v for k, v in doc.items() if k not in skip}, ensure_ascii=False)
                exposed.update(f"boutique/{group}/{number}" for group, number in CASE_PATTERN.findall(text))
    return exposed
