"""Post-hoc receipt-only sensitivity analysis. No model or answer reconstruction."""
from collections import Counter, defaultdict
from contextlib import redirect_stdout
from fractions import Fraction
from io import StringIO
from itertools import combinations
import json
from math import comb
import os
from pathlib import Path
from tempfile import TemporaryDirectory

from adapters import REPO, engine
from blind_event_binding import reconstruct, restore_inputs
from blind_event_coverage import require
from blind_event_evidence import receipt
from blind_node_review import dump


class ReceiptAudit:
    """Grade a named candidate group separately from its receipt selection.

    Requires the same candidate group and pre-read target on the subset.
    Only the offline auditor sees these subsets. The candidate list stays fixed.
    """
    def __init__(self, before, build):
        rows = before["observations"]
        self.ids = tuple(map(receipt, rows))
        require(len(rows) <= 10 and len(set(self.ids)) == len(rows), "Ambiguous receipts")
        self.groups, focus = build(before)
        require(self.groups and focus, "No question or joint group")
        self.options = defaultdict(set)
        for k in range(1, len(rows) + 1):
            for subset in combinations(rows, k):
                groups, target = build(dict(before, observations=list(subset)))
                if target == focus:
                    for group in groups & self.groups:
                        self.options[group].add(frozenset(map(receipt, subset)))
        require(all(frozenset(self.ids) in self.options[g] for g in self.groups), "Unstable full set")

    def score(self, claim, cap):
        if claim is None:
            return "unknown"
        if (not isinstance(claim, dict) or set(claim) != {"members", "sources"}
                or not all(isinstance(v, list) and all(isinstance(x, str) for x in v)
                           and len(set(v)) == len(v) for v in claim.values())):
            return "invalid"
        group = tuple(sorted(claim["members"]))
        refs = frozenset(claim["sources"])
        if not refs or not refs <= set(self.ids) or group not in self.groups:
            return "unsupported"
        if len(refs) > cap:
            return "over_limit"
        valid = self.options[group]
        if refs not in valid:
            return "unsupported"
        if any(other < refs for other in valid):
            return "redundant"
        return "shortest" if len(refs) == min(map(len, valid)) else "irreducible_longer"

    def fill(self, group, cap):
        """Choose exactly min(cap, available) distinct sources uniformly, conditional on group."""
        size = min(cap, len(self.ids))
        counts = Counter()
        for refs in combinations(self.ids, size):
            verdict = self.score(dict(members=list(group), sources=list(refs)), cap)
            counts[verdict] += 1
        n = comb(len(self.ids), size)
        require(sum(counts.values()) == n, "Combination count")
        return dict(sufficient=Fraction(n-counts["unsupported"], n),
                    shortest=Fraction(counts["shortest"], n),
                    redundant=Fraction(counts["redundant"], n))


def audit(root, rt, samples):
    from tools.cloudops import create_k8s_tools, build_tool_registry
    bank, _, _ = restore_inputs(root, rt, samples)
    rules = rt.component.load_rules()
    cells, totals, n_groups = Counter(), defaultdict(Counter), Counter()
    for case, body in bank.values():
        registry = build_tool_registry(create_k8s_tools(str(REPO/"benchmark/boutique"/case[0]/case[1]),
                                                        system="boutique", fault_category=case[0]))
        before = dict(body, observations=body["observations"][:-1])
        trial = ReceiptAudit(before, lambda b: reconstruct(b, rt, rules, registry))
        n_groups[len(trial.groups)] += 1
        for group in trial.groups:
            valid = trial.options[group]
            minimum = min(map(len, valid))
            cells[f"available_{len(trial.ids)}_minimum_{minimum}_valid_{len(valid)}"] += 1
            for cap in (3, 4, 5):
                row = trial.fill(group, cap)
                row["feasible"] = int(minimum <= cap)
                row["copy_all_allowed"] = int(len(trial.ids) <= cap)
                for k, value in row.items():
                    totals[cap][k] += Fraction(value) / len(trial.groups)
    return dict(inputs=len(bank), groups_per_input=n_groups, per_group=cells,
                expected_counts={k: {metric: str(v) for metric, v in values.items()}
                                 for k, values in totals.items()})


def main():
    from reconcile_blind import extract
    from blind_review_batch import verified
    with TemporaryDirectory() as tmp:
        extract(Path(os.environ["RUNNER_TEMP"])/"saved.tar.gz", Path(tmp))
        samples = json.loads((Path(tmp)/"views.json").read_bytes())
        verified(samples)
    with TemporaryDirectory() as tmp, engine(REPO) as rt, redirect_stdout(StringIO()):
        result = audit(Path(tmp), rt, samples)
    print("AUDIT64 specificity", dump(result))


if __name__ == "__main__":
    main()
