"""Fault injection without a provider, credentials or network."""
import unittest

from branch_ledger import SELECT, Denied, paths
from github_branch_store import GitHubStore


class StoreErrorTest(unittest.TestCase):
    def test_rejection_is_terminal_and_redacted(self):
        for phase,kind,errors in [
              ("reserve","RATE_LIMITED",[{"type":"RATE_LIMITED","message":"private-input"}]),
              ("settle","CONFLICT",[{"extensions":{"code":"CONFLICT"}}]),
              ("claim","UNCLASSIFIED",[{"type":"private-input"}]),
              ("private-input","UNCLASSIFIED",{"message":"private-input"})]:
            with self.subTest(kind=kind, phase=phase):
                calls=[]
                def transport(verb,url,data):
                    calls.append((verb,url))
                    return {"errors":errors}
                store=GitHubStore(SELECT,"fixture",transport=transport)
                with self.assertRaises(Denied) as raised:
                    store.commit(SELECT,"1"*40,paths(SELECT)+"journal.json",{"events":[{"kind":phase}]})
                msg=str(raised.exception)
                self.assertIn(kind,msg)
                self.assertIn(phase if phase!="private-input" else "unknown",msg)
                self.assertNotIn("private-input",msg)
                self.assertEqual(calls,[("POST","/graphql")])


if __name__=="__main__":
    unittest.main()
