"""Pinned Advisor certificate-offer intervention; reuse the paired harness.

Private per-prefix evidence fingerprints stay on runner. Same fixed seed,
50-tool ceiling, and exposed cohort. No model or label calls.
"""
import argparse
import json
from pathlib import Path
import cdea_offer_pairs as paired

paired.BASE="c4d17338a14c102e0b81deecb472098770ace94a"
paired.NEW="a0f3b4865e4bae9e60c81277f1cf63a9d6896247"
original_counts=paired.opportunity_counts


def opportunity_counts(evaluated,checks):
    from asrs_relations import assess_relation,Obligation,historical_creation_pattern
    counts=original_counts(evaluated,checks)
    leads=[(c,d) for c,d in evaluated if all(c.conditions[k]=="supported" for k in "BML")
           and c.conditions["X"]=="unknown"]
    certificate_leads=[(c,d) for c,d in leads if d.get("graded_creation_certificate_next_checks")]
    counts["local_leads_with_creation_certificate_offers"]=len(certificate_leads)
    counts["creation_certificate_offered_reads"]=sum(len(d["graded_creation_certificate_next_checks"]) for _,d in certificate_leads)
    pairs=set()
    for c,d in certificate_leads:
        for r,rd in evaluated:
            if r.identity==c.identity or not historical_creation_pattern(c,d,r,rd):
                continue
            rel=assess_relation(c,d,r,rd)
            if rel.obligation==Obligation.BLOCKING and rel.reason!="conflicting_evidence":
                pairs.add((c.identity,r.identity))
    counts["historical_pattern_blocking_pairs_with_lead_offers"]=len(pairs)
    counts["historical_pattern_pairs_admitted"]=len(pairs & {p for check in checks
        for _,_,p in getattr(check,"competition_groups",())})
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
        report["scope"]="exposed_fixed_seed_creation_certificate_offer_reuse_not_pure_ranking_or_accuracy"
        args.out.write_text(json.dumps(report,indent=2),encoding="utf-8")
        print(json.dumps(report))


if __name__=="__main__":
    main()
