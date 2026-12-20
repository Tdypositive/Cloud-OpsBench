"""Optional yield within a source batch. Never close the batch or qualify a stop."""
from asrs_performance import performance_context
from cdea_source_effect_contrast import contrast_updates


def pause_reason(ledger, latest, policy):
    if policy not in ("one_file", "polling") or latest["tool"] != "GetSourceCode":
        return None
    if latest["status"] != "observed" or latest.get("error"):
        return None
    if policy == "one_file":
        return "single_file_control"
    app = latest["args"]["app_name"]
    context = performance_context(ledger, observable=True)
    relevant = [r for r in context["rows"] if r["target"] == "app/"+app]
    if (len(relevant) != 1 or not relevant[0].get("cpu_signal",{}).get("latency_increases")
            or context["source_conflicts"]):
        return None
    # A private delivered set leaves actual prompt delivery untouched.
    updates = contrast_updates(ledger, [e["step"] for e in ledger.entries],
                               [dict(ref=latest["step"])], set())
    for row in updates["rows"]:
        if (row["app"] == app and row["scope"] == "partial_listing_not_execution_or_exclusion"
                and context["source_ref"] in row["observed_effect_refs"]
                and latest["step"] in row["source_refs"]):
            return "review_visible_polling_input"
    return None
