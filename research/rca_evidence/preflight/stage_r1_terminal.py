"""Build the narrow R1 guard in an isolated stage; this is NOT a workflow.

At production handoff the independently approved release must pin this
module, r1_terminal_history.py, exact original staging inputs, the reviewed
attestation digest and frozen plan, and separately verify the live run
terminal, parent ref, no replay, model constraints and source/data SHA set.
No authority is derived from the existence of this helper.
"""
from pathlib import Path
import continuous_stage as orig
import r1_terminal_history as h

WORKFLOW = "rca-r1-conservative-first-release.yml"


def stage(plan, dest, *, attestation):
    if attestation != h.ATTESTATION or h.digest(h.evidence()) != attestation:
        raise ValueError("Missing independently pinned terminal evidence")
    h.check_plan(plan)
    orig.stage(plan, dest, WORKFLOW, h.PREFIX)
    for name in ("r1_terminal_history.py", "continuous_closed_prefix.py"):
        (dest/name).write_text((Path(__file__).resolve().parent/name).read_text())
    journal = dest/"night_journal.py"
    s = journal.read_text()
    fix = orig.fix
    s = fix(s, 'from copy import deepcopy',
            'from copy import deepcopy\nimport r1_terminal_history as recovery')
    s = fix(s, 'def audit(document, prefix, *, plan):',
            'def audit(document, prefix, *, plan):\n'
            '    recovery.check_prefix(document, prefix, plan)')
    s = fix(s, 'set(document) != {"version","limit","expires","batches"}',
            'set(document) - {"terminal_events"} != {"version","limit","expires","batches"}')
    s = fix(s, 'len(arms) != who["expected_arms"] or any(a["state"] != "complete" for a in arms))):',
            '(len(arms) != who["expected_arms"] or any(a["state"] != "complete" for a in arms))\n'
            '                    and i != recovery.N - 1\n'
            '                    and not recovery.prior_closed(batch, batches[:i+1], plan))):')
    # Only after verifying the exact, 12-batch canonical document and the
    # sole maximum charge retained in its final batch. No synthetic settlement.
    s = fix(s, 'or not row["settled"] and (not active or row["charge"] != RESERVE)):',
            'or not row["settled"] and i != recovery.N - 1\n'
            '                       and (not active or row["charge"] != RESERVE)):')
    s = fix(s, '        self._snapshot = None\n\n    def snapshot(self):',
            '        self._snapshot = None\n        self._poisoned = False\n\n'
            '    def snapshot(self):\n        recovery.require(not self._poisoned)')
    s = fix(s, '        state = version, document, sum(map(amount,prior)), current',
            '        recovery.confirm(version, document)\n'
            '        state = version, document, sum(map(amount,prior)), current')
    s = fix(s, '        if current is None:\n            if expected != 0',
            '        recovery.require(not self._poisoned)\n'
            '        recovery.transition(current, value)\n'
            '        if current is None:\n'
            '            document["terminal_events"] = [recovery.event()]\n'
            '            if expected != 0')
    s = fix(s, '        self.store.save(version, document)',
            '        # Poison on conflict, timeout, lost ack, or mismatched readback.\n'
            '        self._poisoned = True\n'
            '        wanted = recovery.blob(document)\n'
            '        self.store.save(version, document)\n'
            '        actual, after = self.store.read()\n'
            '        recovery.require(actual == wanted and recovery.blob(after) == wanted)\n'
            '        self._poisoned = False')
    s = fix(s,'                      journal_digest=digest(document["batches"]))',
            '                      journal_digest=digest(document["batches"]),\n'
            '                      envelope_digest=recovery.digest(document),\n'
            '                      terminal_event_sha256=recovery.ATTESTATION,\n'
            '                      historical_unknown_usage=True,\n'
            '                      retained_historical_charge=recovery.MAXIMUM)')
    compile(s, str(journal), 'exec')
    journal.write_text(s)
