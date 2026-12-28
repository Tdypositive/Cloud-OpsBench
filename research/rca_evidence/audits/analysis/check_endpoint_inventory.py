"""Offline capability audit, separate from the diagnostic action stream."""
from collections import Counter
from contextlib import redirect_stdout
from io import StringIO
import json

from replay_link_context import ROOT, build_tool_registry, create_k8s_tools


def check(directory):
    registry = build_tool_registry(create_k8s_tools(str(directory), system="boutique", fault_category="service"))

    def query(name):
        with redirect_stdout(StringIO()):
            raw = registry["GetResources"]._run(namespace="boutique", resource_type="endpoints", name=name)
        lines = [line.split() for line in raw.strip().splitlines()]
        assert lines and lines[0] == ["NAME", "ENDPOINTS", "AGE"]
        return lines[1:]

    rows = query(None)
    assert rows and len({row[0] for row in rows}) == len(rows)
    result = Counter(cases=1)
    for app, value, age in rows:
        direct, = query(app)
        result["rows"] += 1
        result["matched"] += direct[:2] == [app, value]
        result["empty"] += value == "<none>"
        result["age_differs"] += direct[2] != age
    return result


if __name__ == "__main__":
    totals = Counter()
    for path in (ROOT / "benchmark/boutique/service").glob("*/tool_cache.json"):
        totals.update(check(path.parent))
    print("INVENTORY_AUDIT", json.dumps(totals, sort_keys=True), flush=True)
    assert totals["cases"] == 54 and totals["matched"] == totals["rows"]
