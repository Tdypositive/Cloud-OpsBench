import unittest
from prefix_manifest import ports,inspect


class Manifest(unittest.TestCase):
    def test_ports(self):
        s = dict(action_name="GetResources",action_input=dict(namespace="n",resource_type="services"),
                 observation="NAME TYPE CLUSTER-IP EXTERNAL-IP PORT(S) AGE\nx ClusterIP ip none 80/TCP,90:5010/TCP 1d")
        self.assertEqual(ports([s],"n"),{"x":["80","90"]})
        self.assertFalse(ports([s],"m"))
        self.assertFalse(ports([s,dict(s,observation=s["observation"].replace("80","81"))],"n"))
        s["action_input"]["name"]="x"
        self.assertFalse(ports([s],"n"))

    def test_compare(self):
        raw = """kind: Deployment
metadata: {name: x, namespace: n}
spec:
  template:
    spec:
      containers:
      - env:
        - {name: REMOTE, value: "beta:5050"}
"""
        r = inspect(raw,"n","x",{"beta":["5050"]},"beta")
        self.assertTrue(r["peer_port_match"])
        self.assertEqual(inspect(raw,"n","x",{"beta":["4040"]},"beta")["port_difference"],1)
        self.assertFalse(inspect(raw,"m","x",{},"beta")["parsed"])
        self.assertFalse(inspect(raw+"kind: Deployment\n","n","x",{},"beta")["parsed"])
