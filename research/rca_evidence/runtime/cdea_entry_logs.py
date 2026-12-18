"""Experimental scoped error-summary acquisition. No causal promotion."""
from asrs_performance import alert_rows
from asrs_scheduling import check, observed_rows, same_read
from performance_context_sources import dependency_context


def entry_batch(ledger):
    rows = [(e, raw) for e, raw in observed_rows(ledger) if not e.get("error")]
    ref, raw = same_read([(e["step"], raw) for e, raw in rows
                          if e["tool"] == "GetAlerts" and not e["args"]])
    affected = {a["target"][4:] for a in alert_rows(raw) or []
                if a["target"].startswith("app/") and
                {"service_latency", "success_rate_drop"}.intersection(a["categories"])}
    entries = []
    for name in sorted(affected):
        basis, graph = same_read([(e["step"], g) for e, g in rows
                                  if e["tool"] == "GetServiceDependencies"
                                  and e["args"] == {"service_name": name}])
        if (graph and graph.splitlines()[:2] == [
                f"[Service]: {name} (Entrypoint)", "[Upstream (Called By)]: (User Traffic)"]
                and dependency_context(graph, name) == "displayed_downstream"):
            entries.append((name, basis))
    if len(entries) != 1:
        return None
    name, basis = entries[0]
    args = {"namespace": ledger.namespace, "service_name": name}
    if any(e["tool"] == "GetErrorLogs" and e["args"].get("service_name") == name
           and e["args"].get("namespace") == ledger.namespace for e in ledger.entries):
        return None
    offer = check("GetErrorLogs", args, ref,
                  "Compare entry errors with the observed latency or success-rate anomaly.",
                  "A sample does not bind the alert clock, request path or fault origin.")
    return ("entry_log_context", [[offer]], {(name,)}, -1, {ref, basis})
