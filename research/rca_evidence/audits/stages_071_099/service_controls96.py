"""Fixed public snapshot inputs from eight previously examined development cases."""
import json
from pathlib import Path
from types import SimpleNamespace
from itertools import permutations

from cdea_integrated import decide
from evidence_ledger import EvidenceLedger

DATA = Path(__file__).resolve().parents[4] / "benchmark/boutique/service"
CASES = (2, 6, 10, 17, 25, 33, 41, 49)


def controls(number):
    cache = json.loads((DATA / str(number) / "tool_cache.json").read_text())
    keys = ['GetErrorLogs:{"namespace":"boutique","service_name":"frontend"}',
            'GetResources:{"resource_type":"services","name":"","namespace":"boutique"}',
            'GetAppYAML:{"app_name":"checkoutservice"}']
    changed = 0
    for seq in permutations(keys):
        ledger = EvidenceLedger("boutique")
        ledger.state = {}
        ledger.evaluated = []
        for i, key in enumerate(seq, 1):
            name, args = key.split(":", 1)
            raw = cache[key]
            ledger.append(SimpleNamespace(step_id=i, action_name=name, action_input=json.loads(args),
                                          action_type="tool", error=None,
                                          observation=raw if isinstance(raw, str) else json.dumps(raw)))
        old, new = [decide(ledger, {}, address=enable) for enable in (False, True)]
        if old != new:
            (msg,), reason = new
            if reason != "reuse" or msg["refs"] != [1, 2, 3] or "template_edge" not in msg:
                raise AssertionError("Unexpected suggestion")
            changed += 1
    return dict(case=number, permutations=6, comparisons=changed)


if __name__ == "__main__":
    print(json.dumps([controls(n) for n in CASES], indent=2))
