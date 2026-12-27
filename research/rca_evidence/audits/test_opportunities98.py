import json
from types import SimpleNamespace
import unittest
from unittest.mock import patch
from replay98 import pending,refresh
from opportunities98 import canonical,scope,linked,options,run,DETAIL,LIST
from tools.cloudops import create_k8s_tools,build_tool_registry
from tempfile import TemporaryDirectory
from pathlib import Path


def step(tool, args, raw, idx=1):
    return dict(step_id=idx,action_type="tool",action_name=tool,action_input=args,
                observation=raw,error=None)


def packet(name):
    return dict(check=dict(tool=DETAIL,arguments={"name":name}),refs=[1])


class Reconsider(unittest.TestCase):
    def test_match_required(self):
        old = dict(reason="offer",packet=packet("x"))
        self.assertEqual(pending([old]),packet("x"))
        self.assertEqual(pending([old,dict(reason="unchanged",frontier=[packet("x")])]),packet("x"))
        self.assertIsNone(pending([old,dict(reason="unchanged",frontier=[packet("y")])]))
        self.assertIsNone(pending([dict(reason="unchanged",frontier=[packet("x")])]))

    def test_no_override(self):
        old = dict(reason="offer",packet=packet("x"))
        for reason in ["conflict","unresolved_tie","reuse","no_admissible_check","no_new_receipt"]:
            self.assertIsNone(pending([old,dict(reason=reason,frontier=[packet("x")])]))
        self.assertIsNone(pending([old,dict(reason="unchanged",frontier=[{"refs":[1]}])]))

    def test_stale_or_unsupported(self):
        old = dict(reason="offer",packet=packet("x"))
        acc = SimpleNamespace(records=[old,dict(reason="no_new_receipt")],
                              ledger=SimpleNamespace(entries=[]),registry={})
        for reason in ["conflict","offer","reuse"]:
            with patch("cdea_integrated.decide",return_value=([packet("x")],reason)):
                self.assertIsNone(refresh(acc,[]))


class Scope(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        with TemporaryDirectory() as d:
            (Path(d)/"tool_cache.json").write_text("{}")
            cls.reg=build_tool_registry(create_k8s_tools(d))

    def test_signature(self):
        def read(resource,ns="n"):
            return canonical(DETAIL,dict(namespace=ns,name="a",resource_type=resource),self.reg,"n")
        self.assertEqual(read("pod"),read("pods"))
        self.assertNotEqual(scope(read("pods")),scope(read("services")))
        self.assertIsNone(read("pods","other"))
        self.assertIsNone(read("unknown"))
        self.assertIsNone(canonical("not_registered",{},self.reg,"n"))

    def test_no_repeat(self):
        a = dict(resource_type="pods",namespace="n")
        history = [step(LIST,a,"NAME READY\nx 0/1"),step(DETAIL,dict(a,name="x"),"error")]
        pool = options(history,"n",self.reg)
        self.assertNotIn(canonical(LIST,a,self.reg,"n"),pool)
        self.assertNotIn(canonical(DETAIL,dict(a,name="x"),self.reg,"n"),pool)
        self.assertEqual(pool,options(history[::-1],"n",self.reg))

    def test_wrong_binding(self):
        k=canonical(DETAIL,dict(resource_type="pods",namespace="n",name="x"),self.reg,"n")
        with patch("opportunities98.snapshot",return_value="Name: y\nNamespace: n"):
            self.assertTrue(run(k,self.reg,2)["error"])


class Links(unittest.TestCase):
    def check(self,text,rows,ns="n"):
        a = ("GetAppYAML",json.dumps(dict(app_name="dest")))
        table = step(LIST,dict(namespace=ns,resource_type="services"),
                     "NAME TYPE CLUSTER-IP\n"+rows,2)
        log = step("GetErrorLogs",dict(namespace="n",service_name="caller"),text)
        return linked([log,table],"n",[a])

    def test_unique_address_or_name(self):
        row="dest ClusterIP 10.0.0.1"
        self.assertTrue(self.check("dial 10.0.0.1:80",row))
        self.assertTrue(self.check("dest",row))
        self.assertFalse(self.check("dest",row,"other"))
        self.assertFalse(self.check("dest2",row))
        self.assertFalse(self.check("caller","caller ClusterIP 10.0.0.1"))

    def test_ambiguous(self):
        self.assertFalse(self.check("10.0.0.1","dest ClusterIP 10.0.0.1\nb ClusterIP 10.0.0.1"))
        self.assertFalse(self.check("dest b","dest ClusterIP 10.0.0.1\nb ClusterIP 10.0.0.2"))
