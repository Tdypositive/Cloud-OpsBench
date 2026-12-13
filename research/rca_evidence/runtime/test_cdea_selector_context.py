import unittest
from types import SimpleNamespace
from cdea_selector_context import selector_context


class SelectorContext(unittest.TestCase):
    def setUp(self):
        self.raw={2:"Name: api\nNamespace: ns\nSelector: app=demo,track=stable\nEndpoints: <none>\n",
                  -1:"Name: api\nNamespace: ns\nLabels: track=stable\nPod Template:\n  Labels: app=demo\n  Containers:\n"}
        self.entries=[dict(step=r,tool="DescribeResource",args=dict(namespace="ns",name="api",resource_type=k))
                      for r,k in [(2,"svc"),(-1,"deployment")]]
        self.recent=[dict(ref=-1,tool="DescribeResource",effect=dict(outcome="observed"))]

    def view(self):
        return selector_context(SimpleNamespace(namespace="ns",entries=self.entries,raw=self.raw.get),
                                self.recent,set(self.raw))

    def test_only_template_labels_count(self):
        self.assertEqual(self.view()[0]["unmatched_template_keys"],["track"])
        self.raw[-1]=self.raw[-1].replace("  Containers:", "          track=stable\n  Containers:")
        self.assertFalse(self.view())

    def test_conflict_and_repeated(self):
        self.entries.append(dict(self.entries[0],step=5))
        self.raw[5]=self.raw[2].replace("stable","blue")
        self.assertFalse(self.view())
        self.raw[5]=self.raw[2]
        self.recent[0]["effect"]["outcome"]="repeat"
        self.assertFalse(self.view())

    def test_unknown_not_empty(self):
        original=self.raw[2]
        for value in ("","Endpoints: 10.0.0.1:80","Endpoints: \nEndpoints: "):
            self.raw[2]=original.replace("Endpoints: <none>",value)
            self.assertFalse(self.view())

    def test_unbound_or_ambiguous(self):
        original=self.raw[-1]
        for value in ("app=other","app=demo,app=other","<none>"):
            self.raw[-1]=original.replace("app=demo",value)
            self.assertFalse(self.view())
        self.raw[-1]=original.replace("Namespace: ns","Namespace: wrong")
        self.assertFalse(self.view())
        self.raw[-1]=original.split("  Containers:")[0]
        self.assertFalse(self.view())
