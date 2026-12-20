import unittest
from source_reachability import peer_route,opened


class Routes(unittest.TestCase):
    def test_route_scope(self):
        raw=("Name: api\nNamespace: lab\nSelector: tier=a\nPort: web 80/TCP\n"
             "TargetPort: 4000/TCP\nEndpoints: 10.1.2.3:4000")
        def read(s):
            return peer_route(s,"lab","api","10.1.2.3",4000)
        self.assertEqual(read(raw),80)
        self.assertEqual(read(raw.replace("80/TCP","4000/TCP")),4000)
        for bad in (None,raw.replace("api","other"),raw.replace("lab","peer"),
                raw.replace("TCP","UDP"),raw.replace("4000","4001"),
                raw.replace("10.1.2.3","10.1.2.4"),raw+",10.1.2.5:4000",
                raw+"\nPort: other 91/TCP",raw.replace("80/TCP","0/TCP")):
            self.assertIsNone(read(bad))

    def test_exact_positive(self):
        raw="api (10.1.2.3:80) open\nConnection Succeeded"
        self.assertTrue(opened(raw,"api","10.1.2.3",80))
        for bad in (None,"Connection Failed",raw+" extra",raw.replace(":80",":90"),
                    raw.replace("api","alt"),raw.replace("2.3","3.3")):
            self.assertFalse(opened(bad,"api","10.1.2.3",80))
