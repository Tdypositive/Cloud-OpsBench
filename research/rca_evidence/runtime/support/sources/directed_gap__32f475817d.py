"""Report which evidence is missing for the conclusion the agent actually proposed."""

from dataclasses import replace
from pathlib import Path
import sys


HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "v3.1调度判断端到端预实验"))
import run_scheduler_pilot as pilot


class DirectedGapASRS(pilot.LabASRS):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        original = self.base_scope

        def explain(ledger, candidate):
            finding = original(ledger, candidate)
            if (candidate["root_cause"] != pilot.AVAILABLE or candidate["fault_object"] != pilot.TARGET
                    or finding.status != "unresolved"):
                return finding
            details = finding.details | {"missing": ["observed_applicable_provider_serving"]}
            return replace(finding, scope=pilot.POSITIVE_SCOPE, details=details,
                           reason="No applicable provider is verified performing this function in the observed window. "
                                  "Verifying availability requires a successful scheduling event for the same Pod UID "
                                  "with a reporting instance bound to the applicable scheduler.")

        self.base_scope = explain
