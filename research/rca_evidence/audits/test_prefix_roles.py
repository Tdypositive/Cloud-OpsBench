import unittest
from prefix_roles import lookup,single_peer,alias,endpoints


class Roles(unittest.TestCase):
    def test_unique(self):
        msg = "lookup beta on z: no such host"
        self.assertEqual(single_peer(msg,"x",{"x","beta"}),"beta")
        self.assertIsNone(single_peer(msg+" other","x",{"other","beta"}))

    def test_do_not_guess(self):
        msg = "lookup beta-x on z: no such host"
        self.assertIsNone(single_peer(msg,"x",{"beta"}))
        self.assertIsNone(single_peer("lookup beta","x",{"beta"}))
        self.assertIsNone(single_peer(msg,"beta-x",{"beta-x"}))

    def test_qualified(self):
        self.assertEqual(alias("a.b.svc","a"),"qualified")
        self.assertEqual(alias("aa","a"),"other")
        self.assertEqual(lookup("lookup b: no such host"),["b"])

    def test_scoped_manifest(self):
        raw = """kind: Deployment
metadata: {name: x, namespace: n}
spec:
  template:
    spec:
      containers:
      - env:
        - {name: REMOTE, value: "beta:5050"}
"""
        self.assertEqual(endpoints(raw,"n","x"),(True,[("beta","5050")]))
        self.assertEqual(endpoints(raw,"n","z"),(False,[]))
        self.assertEqual(endpoints(raw,"m","x"),(False,[]))
