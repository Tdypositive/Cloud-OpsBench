"""Use the existing CDEA selector for typed gaps across evidence mechanisms."""

from dataclasses import dataclass
from pathlib import Path
import sys


HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "v3.1调度缺口补查闭环"))

import run_followup_pilot as scheduler
from claim_review import action_key, select_check, validated_arguments
from selection import Action, Branch, Question, select


core, r = scheduler.core, scheduler.r


@dataclass(frozen=True)
class Check:
    name: str
    tool: str
    args: dict
    basis: int
    outputs: frozenset
    supports: str
    challenges: str

    def wire(self):
        return {"tool": self.tool, "arguments": self.args, "basis": self.basis,
                "supports": self.supports, "challenges": self.challenges}


@dataclass(frozen=True)
class Assessment:
    status: str
    known: frozenset
    proof: dict


def append_observation(ledger, tool, arguments, observation, error=None):
    ref = min((0, *(row["step"] for row in ledger.entries))) - 1
    ledger.append(core.StepRecord(ref, "", "", action_type="tool", action_name=tool, action_input=arguments,
                                   observation=observation, error=error))


def run_gap(ledger, state, registry, question, checks, assess, *, enabled, budget):
    """Plan one real read at a time. Only the assessor can certify earned slots."""
    settings = r.Settings(tools=budget)
    tools = r.BudgetedTools(registry, ledger, state, settings)
    readings, decisions = [], []
    finding = assess(ledger)
    initial = finding
    # The selected check is already identified by its action signature. This map only resolves its tool arguments.
    while enabled and finding.status == "unresolved" and tools.remaining > 0:
        offered = checks(ledger, finding)
        _, admissible = select_check([check.wire() for check in offered], ledger, registry)
        allowed = {action_key(row["tool"], validated_arguments(row["tool"], row["arguments"], registry, ledger.namespace))
                   for row in admissible}
        current = {item.name: item for item in offered
                   if (args := validated_arguments(item.tool, item.args, registry, ledger.namespace)) is not None
                   and action_key(item.tool, args) in allowed}
        moves = [Action(item.name, item.outputs) for item in current.values()]
        decision = select(question, finding.known, moves, set(), tools.remaining, "cdea")
        decisions.append(decision)
        item = current.get(decision["selected"])
        if not item:
            break
        response = tools.execute(item.tool, item.args)
        append_observation(ledger, item.tool, item.args, response.get("observation"), response.get("error"))
        readings.append({"check": item.wire(), "receipt": ledger.entries[-1]})
        finding = assess(ledger)
    return {"initial": initial.proof, "initial_status": initial.status, "status": finding.status, "proof": finding.proof,
            "earned_slots": sorted(finding.known), "decisions": decisions, "archive_reads": readings, "tool_calls": tools.calls}
