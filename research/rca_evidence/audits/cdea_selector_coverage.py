"""Label-free cache observability audit. Does not simulate agent choices."""
from collections import Counter
import json
from types import SimpleNamespace

from cdea_log_roles import log_roles
from cdea_selector_context import selector_context
from native_main_experiment import ROOT
from observation_helpers import resource_type
from paired_cdea_development import install_denials
from route_cdea_paired_preflight import raw_cache


def profile(path):
    entries, raw, logs = [], {}, []
    namespace = path.parents[2].name
    for key, value in raw_cache(path).items():
        tool, _, wire = key.partition(":")
        if tool not in {"DescribeResource", "GetErrorLogs"}:
            continue
        args = json.loads(wire)
        if args.get("namespace") != namespace:
            continue
        if tool == "GetErrorLogs":
            logs.append((args.get("service_name"), value))
        elif resource_type(args) in {"service","services","svc","deployments"}:
            ref = len(entries)+1
            entries.append(dict(step=ref, tool=tool, args=args))
            raw[ref] = value
    ledger = SimpleNamespace(entries=entries, namespace=namespace, raw=raw.get)
    fresh = [dict(ref=e["step"],tool=e["tool"],effect={"outcome":"observed"}) for e in entries]
    contrasts = selector_context(ledger, fresh, set(raw))
    roles = {role for row in contrasts for source, value in logs
             if source and source != row["name"] for role in log_roles(value,row["name"],namespace)}
    return dict(scanned=1, with_descriptions=int(bool(entries)), with_contrast=int(bool(contrasts)),
                contrasts=len(contrasts), with_connection_target=int("connection_target" in roles),
                with_lookup_target=int("lookup_target" in roles))


if __name__ == "__main__":
    install_denials(ROOT)
    total = Counter()
    for cache in sorted((ROOT/"benchmark/boutique/service").glob("*/tool_cache.json")):
        if cache.parent.name.isdigit():
            total.update(profile(cache))
    assert total["scanned"] and total["with_descriptions"]
    print("SELECTOR_COVERAGE "+json.dumps(dict(total, provider_calls=0, labels_read=0,
          scope="available_snapshots_only_not_model_exposure_or_accuracy")))
