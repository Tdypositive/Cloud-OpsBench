"""Observation-derived complementary evidence obligations for CDEA.

These goals state which independent channel can contextualize a measured
effect, not which fault generated it. No benchmark labels, future reads,
probability, causal verdict or stop control. Share the same scope between
planning and evidence projection so an acquired input cannot become invisible
merely because the incident was observed through a different native tool.
"""
from asrs_performance import performance_context
from asrs_code_defect import scoped_oom_observations
from asrs_scheduling import observed_rows
from evidence_ledger import described_pod
from observation_helpers import resource_type


def resource_comparison_goals(ledger):
    observed={e["step"] for e in ledger.entries
              if e["status"]=="observed" and not e.get("error")}
    goals={}
    def add(app,dimension,refs):
        refs=set(refs)&observed
        if not refs:
            return
        goals.setdefault(app,{}).setdefault(dimension,set()).update(refs)
    context=performance_context(ledger,observable=True)
    if not context["source_conflicts"] and context["source_ref"] in observed:
        for row in context["rows"]:
            if row["target"].startswith("app/") and row.get("cpu_signal"):
                add(row["target"][4:],"cpu",[context["source_ref"]])
    apps=set()
    for e,raw in observed_rows(ledger):
        if (e["tool"]=="DescribeResource" and resource_type(e["args"])=="pods"
                and e["args"].get("namespace")==ledger.namespace):
            app=(described_pod(raw).get("labels") or {}).get("app")
            if isinstance(app,str) and app:
                apps.add(app)
    for app in sorted(apps):
        effects,conflicts=scoped_oom_observations(ledger,app)
        if effects and not conflicts:
            add(app,"memory",(item["ref"] for item in effects))
    return {app:{dimension:sorted(refs) for dimension,refs in sorted(dimensions.items())}
            for app,dimensions in sorted(goals.items())}
