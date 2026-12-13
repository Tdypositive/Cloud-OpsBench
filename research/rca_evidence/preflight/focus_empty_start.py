"""Transfer only a verified zero-request launch. Never retry a write or a model call."""
from copy import deepcopy
import time
import json

from route_cdea_live_guard import Denied, GitHubCAS as Contents, Ledger as Guard, PLAN

EMPTY_SHA = "a1dad6d58fe48a3ea0681897d0317c80a8e6b10c"
PREVIOUS = dict(identity=dict(plan=PLAN, attempt=1, limit=5000000, run="49135272648"),
                arms=[dict(pair=["boutique/service/53", "native_baseline"], state="active")], rows=[])


def require_empty(store):
    if store.read() != (EMPTY_SHA, PREVIOUS):
        raise Denied("Expected the exact empty predecessor")


class Ledger(Guard):
    def claim(self):
        require_empty(self.store)
        if self.identity["limit"] != 5000000 or self.identity == PREVIOUS["identity"]:
            raise Denied("Invalid handoff")
        self.store.save(EMPTY_SHA, dict(identity=self.identity, arms=[], rows=[]))


class GitHubCAS(Contents):
    """Read only the acknowledged state after our last write."""
    expected = None

    def save(self, expected, value):
        super().save(expected, value)
        self.expected = json.loads(json.dumps(value))

    def read(self):
        for delay in (0, .25, .5, 1, 2, 4):
            if delay:
                time.sleep(delay)
            version, state = super().read()
            if self.expected is None or state == self.expected:
                return version, state
        raise Denied("Acknowledged ledger state not visible")


def check():
    from unittest.mock import patch
    from types import SimpleNamespace
    guard = object.__new__(Ledger)
    guard.identity = dict(PREVIOUS["identity"], run="fixture")
    store = guard.store = GitHubCAS(None)
    with patch.object(Contents, "read", return_value=(EMPTY_SHA, PREVIOUS)), \
            patch.object(Contents, "save") as write:
        guard.claim()
        write.assert_called_once_with(EMPTY_SHA, dict(identity=guard.identity, arms=[], rows=[]))
    # Arm identities are tuples in memory, arrays on the GitHub wire.
    latest = deepcopy(store.expected)
    latest["arms"].append(dict(pair=("sample","native_baseline"),state="active"))
    with patch.object(Contents,"save"):
        store.save("previous",latest)
    latest = json.loads(json.dumps(latest))
    assert store.expected == latest
    with patch.object(Contents, "read", side_effect=[(0,None),(EMPTY_SHA, PREVIOUS),("new",latest)]), \
            patch.object(time,"sleep"):
        assert store.read() == ("new",latest)
    for state in (dict(PREVIOUS, arms=[{}]), dict(PREVIOUS, rows=[{}]), latest, None):
        guard.store = SimpleNamespace(read=lambda: (EMPTY_SHA, state))
        try:
            guard.claim()
        except Denied:
            continue
        raise AssertionError("Nonempty or invalid predecessor accepted")


if __name__ == "__main__":
    check()
