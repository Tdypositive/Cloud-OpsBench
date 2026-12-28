"""Pinned Advisor component-discovery intervention; reuse the paired harness.

Private per-prefix evidence fingerprints stay on runner. Same fixed seed,
50-tool ceiling, and exposed cohort. No model or label calls.
"""
import argparse
import json
from pathlib import Path
import cdea_offer_pairs as paired

paired.BASE="d5fe92c7efe9e5d6e899a8d013a2aec74baa9d9f"
paired.NEW="cec122c0a7538013824f598a6fb4c4572d68f9b6"
original_counts=paired.opportunity_counts


def opportunity_counts(evaluated,checks):
    counts=original_counts(evaluated,checks)
    discovered=[c for c in checks if c.role=="component_discovery"]
    counts["component_discovery_offers"]=len(discovered)
    counts["component_node_detail_offers"]=sum(c.tool=="DescribeResource" for c in discovered)
    counts["component_status_offers"]=sum(c.tool=="CheckNodeServiceStatus" for c in discovered)
    counts["component_peer_certificate_offers"]=sum(c.role=="validator_read" and c.tool=="CheckNodeServiceStatus" for c in checks)
    counts["prefix_with_component_discovery"]=bool(discovered)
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
        report["scope"]="exposed_fixed_seed_component_discovery_not_pure_ranking_or_accuracy"
        args.out.write_text(json.dumps(report,indent=2),encoding="utf-8")
        print(json.dumps(report))


if __name__=="__main__":
    main()
