"""Freeze a label-free stratified evaluation cohort with explicit exposure limits.

No provider, ground-truth, or raw snapshot contents are read. Case identity
enumeration uses tracked tool_cache paths. Exclude known development examples
and literal case references in current tracked research/CI text. This is a
fresh-to-known-development sample, NOT proven blind to skill construction,
historical conversation, or earlier automated scans.
"""
import argparse
from collections import Counter
from hashlib import sha256
import json
from pathlib import Path
import random
import re
import subprocess

PATTERN=re.compile(r"(?<![a-zA-Z0-9_])boutique/[a-z_]+/[0-9]+(?![0-9])")
TRACKED_CACHE=re.compile(r"benchmark/(boutique/[a-z_]+/[0-9]+)/tool_cache\.json")
SEED=20261209
SIZE=12
HARD_CATEGORIES=frozenset({'performance','codedefect'})


def select(candidates,excluded,size=SIZE,seed=SEED):
    available=sorted(set(candidates)-set(excluded))
    groups={}
    for case in available:
        groups.setdefault(case.split("/")[1],[]).append(case)
    if size>len(available) or size<2*len(groups):
        raise ValueError("Sample size incompatible with eligible strata")
    # Give each category two cases, then allocate remaining slots by the
    # largest current proportional quota deficit. Category counts and
    # deterministic identity order, never outcomes, control allocation.
    quotas={k:min(2,len(v)) for k,v in groups.items()}
    while sum(quotas.values())<size:
        k=max((k for k,v in groups.items() if quotas[k]<len(v)),
              key=lambda k:(size*len(groups[k])/len(available)-quotas[k],k))
        quotas[k]+=1
    rng=random.Random(seed)
    chosen=sorted(case for k in sorted(groups) for case in rng.sample(groups[k],quotas[k]))
    return chosen,quotas


def build(root):
    root=Path(root).resolve()
    tracked=subprocess.check_output(["git","-C",str(root),"ls-files","-z"]).decode().split("\0")
    candidates={m.group(1) for name in tracked if (m:=TRACKED_CACHE.fullmatch(name))}
    if not candidates:
        raise ValueError("No tracked Boutique snapshot inventory")
    excluded=set()
    sources={}
    skipped=[]
    for name in tracked:
        if not name.startswith(("research/rca_evidence/",".github/workflows/")):
            continue
        path=root/name
        if path.name==Path(__file__).name or path.suffix not in {".json",".jsonl",".csv",".py",".md",".txt",".yml",".yaml"}:
            continue
        if path.stat().st_size>5_000_000:
            skipped.append(name)
            continue
        raw=path.read_bytes()
        matches=set(PATTERN.findall(raw.decode("utf-8",errors="replace")))&candidates
        if matches:
            excluded.update(matches)
            sources[name]={"count":len(matches),"sha256":sha256(raw).hexdigest()}
    hard={c for c in candidates if c.split('/')[1] in HARD_CATEGORIES}
    if {c.split('/')[1] for c in hard}!=HARD_CATEGORIES:
        raise ValueError('Both official Hard categories must be present')
    selected,quotas=select(hard,excluded)
    assert set(quotas)==HARD_CATEGORIES
    def by_category(items):
        return dict(sorted(Counter(c.split("/")[1] for c in items).items()))
    skills=[name for name in tracked if name.startswith("agents/cloudops_skill_agent/harness/skills/")
            and Path(name).suffix in {".yaml",".yml",".json"}]
    skill_fingerprints={name:sha256((root/name).read_bytes()).hexdigest() for name in skills}
    assert not set(selected)&excluded
    cohort={"schema":1,"purpose":"development_only_not_confirmatory_test",
            "note":"Prespecified Hard-only development evaluation. No known literal development reference; not certified held-out or skill-disjoint. Do not tune on this cohort and then claim confirmatory results.",
            "cases":selected,"provenance":{"seed":SEED,"selection":"category-stratified seeded sampling; minimum two then proportional deficit",
                "source_inventory":"tracked benchmark/boutique/*/*/tool_cache.json paths only",
                "eligible_count":len(hard-excluded),"total_count":len(hard),"difficulty":"Hard","difficulty_source":"Cloud-OpsBench v3 Table 2","hard_categories":sorted(HARD_CATEGORIES),
                "known_reference_exclusions":sorted(excluded),"excluded_count":len(excluded),
                "population_by_category":by_category(hard),"eligible_by_category":by_category(hard-excluded),
                "sample_by_category":quotas,"reference_sources":sources,"oversize_text_not_scanned":skipped,
                "skill_files_sha256":skill_fingerprints,
                "limitations":["prior automated scans included all snapshots","historical exposure not exhaustively reconciled",
                    "skill construction case IDs not verified","literal references do not capture computed or untracked case IDs",
                    "Boutique only: native main experiment currently restricts case identifiers","Hard-only development sample does not estimate all-category performance"]}}
    return cohort


if __name__=="__main__":
    p=argparse.ArgumentParser()
    p.add_argument("--root",type=Path,default=Path(__file__).resolve().parents[3])
    p.add_argument("--out",type=Path,required=True)
    a=p.parse_args()
    cohort=build(a.root)
    with a.out.open("x",encoding="utf-8") as f:
        json.dump(cohort,f,sort_keys=True,indent=2)
    v=cohort["provenance"]
    print(json.dumps({"expanded_native_cohort":{"selected":len(cohort["cases"]),
        "population":v["population_by_category"],"excluded":v["excluded_count"],
        "eligible":v["eligible_by_category"],"sample":v["sample_by_category"],
        "skill_files":len(v["skill_files_sha256"]),"reference_sources":len(v["reference_sources"]),
        "oversize_unscanned":len(v["oversize_text_not_scanned"]),"new_model_requests":0,
        "certified_held_out":False,"cases":cohort["cases"]}}))
