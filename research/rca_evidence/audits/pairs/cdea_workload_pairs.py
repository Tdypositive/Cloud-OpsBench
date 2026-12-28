"""Pinned Advisor workload-discovery intervention; reuse the paired harness.

Private per-prefix evidence fingerprints stay on runner. Same fixed seed,
50-tool ceiling, and exposed cohort. No model or label calls.
"""
import argparse
import json
from pathlib import Path
import cdea_offer_pairs as paired

paired.BASE="2f1efd319777db942568dd37e8d9d4db04950b70"
paired.NEW="775f29d6777996aebb19342829030eba4123e51d"
original_counts=paired.opportunity_counts


def opportunity_counts(evaluated,checks):
    counts=original_counts(evaluated,checks)
    for role in ("service_workload_discovery","performance_workload_discovery"):
        discovered=[c for c in checks if c.role==role]
        counts[role+"_offers"]=len(discovered)
        counts[role+"_prefixes"]=bool(discovered)
    return counts


def main():
    paired.opportunity_counts=opportunity_counts
    parser=argparse.ArgumentParser(description=__doc__)
    sub=parser.add_subparsers(dest="mode",required=True)
    p=sub.add_parser("run");p.add_argument("--root",type=Path,required=True);p.add_argument("--out",type=Path,required=True)
    p=sub.add_parser("compare");p.add_argument("--baseline",type=Path,required=True);p.add_argument("--refactored",type=Path,required=True);p.add_argument("--out",type=Path,required=True)
    args=parser.parse_args()
    if args.mode=="run":
        paired.run(args.root.resolve(),args.out)
    else:
        report=paired.compare(json.loads(args.baseline.read_text()),json.loads(args.refactored.read_text()))
        report["scope"]="exposed_fixed_seed_workload_discovery_not_pure_ranking_or_accuracy"
        args.out.write_text(json.dumps(report,indent=2),encoding="utf-8")
        print(json.dumps(report))


if __name__=="__main__":
    main()
