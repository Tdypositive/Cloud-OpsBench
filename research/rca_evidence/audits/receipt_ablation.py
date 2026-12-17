"""Fixed-observation receipt ablation, not a policy or model counterfactual."""
import json
import replay_link_context as rc


def snapshot(ledger):
    return {(h, k): f["verdict"] for h, q in ledger.state["Q"].items()
            for k, f in q["conditions"].items()}


def probe(ledger):
    baseline = snapshot(ledger)
    targets = {a["ref"] for a in ledger.actions if a["ref"] < 0
               and a["effect"]["outcome"] == "no_tracked_diagnostic_effect"}
    results = []
    for ref in [None] + sorted(targets):
        reduced = rc.OnlineLedger(ledger.namespace)
        for e in ledger.entries:
            if e["step"] == ref:
                continue
            reduced.append(rc.record(e["step"], e["tool"], e["args"],
                                     ledger.raw(e["step"]), e.get("error")))
            if e["step"] > 0:
                reduced.update_semantics([])
        after = snapshot(reduced)
        changes = [dict(candidate=h, axis=k, before=baseline.get((h,k)),
                        after=after.get((h,k))) for h,k in sorted(baseline.keys() | after.keys())
                   if baseline.get((h,k)) != after.get((h,k))]
        if ref is None:
            if changes:
                return [dict(ref=None, reconstruction_mismatch=changes)]
            continue
        entry = next(e for e in ledger.entries if e["step"] == ref)
        results.append(dict(ref=ref, tool=entry["tool"], args=entry["args"], changes=changes,
                            lost_verified=sum(x["before"] in ("supported","refuted") and
                                              x["after"] not in ("supported","refuted") for x in changes),
                            polarity_reversal=sum({x["before"],x["after"]} == {"supported","refuted"}
                                                  for x in changes)))
    return results


def main():
    for family in ("service", "runtime", "scheduling", "performance"):
        for path in sorted((rc.ROOT / "golden-trajectory/boutique" / family).glob("*/path1.json")):
            directory = rc.ROOT / "benchmark/boutique" / family / path.parent.name
            registry = rc.build_tool_registry(rc.create_k8s_tools(str(directory), system="boutique", fault_category=family))
            rows = json.loads(path.read_bytes())["diagnostic_trace"]
            result = []
            rc.replay(rows, registry, "boutique", True, observe=lambda ledger: result.extend(probe(ledger)))
            print(json.dumps(dict(case=family+"/"+path.parent.name, ablations=result), sort_keys=True))


if __name__ == "__main__":
    main()
