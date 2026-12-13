"""Use a fresh create-only ledger. Never retry model calls or writes."""
from copy import deepcopy
import time
import json

from route_cdea_live_guard import Denied, GitHubCAS as Contents, Ledger, PLAN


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
    guard = object.__new__(Ledger)
    guard.identity = dict(plan=PLAN,run="fixture",attempt=1,limit=5000000)
    store = guard.store = GitHubCAS(None)
    with patch.object(Contents,"save") as write:
        guard.claim()
        write.assert_called_once_with(0,dict(identity=guard.identity,arms=[],rows=[]))
    empty = deepcopy(store.expected)
    # Arm identities are tuples in memory, arrays on the GitHub wire.
    latest = deepcopy(store.expected)
    latest["arms"].append(dict(pair=("sample","native_baseline"),state="active"))
    with patch.object(Contents,"save"):
        store.save("previous",latest)
    latest = json.loads(json.dumps(latest))
    assert store.expected == latest
    with patch.object(Contents, "read", side_effect=[(0,None),("previous",empty),("new",latest)]), \
            patch.object(time,"sleep"):
        assert store.read() == ("new",latest)
    with patch.object(Contents,"read",return_value=("previous",empty)), patch.object(time,"sleep"):
        try:
            store.read()
        except Denied:
            return
        raise AssertionError("Unconfirmed state accepted")


if __name__ == "__main__":
    check()
