"""Fixture-only proof of trustworthy readback and one-attempt reserves."""
import base64
from types import SimpleNamespace as NS
from unittest import TestCase

from continuous_cas_wire import DurableCAS, blob_sha, reason

class Denied(RuntimeError):
    pass

def response(code,payload=None,headers=None):
    return NS(status_code=code,headers=headers or {},json=lambda:payload)

def blob(data):
    encoded=base64.b64encode(data).decode()
    return response(200,dict(content=encoded,sha=blob_sha(encoded),encoding="base64"))

class Client:
    def __init__(self,reads=(),writes=()):
        self.reads=list(reads)
        self.writes=list(writes)
        self.calls=[]
    def get(self,url,**args):
        self.calls.append(("get",args))
        r=self.reads.pop(0)
        if isinstance(r,Exception):
            raise r
        return r
    def put(self,url,**args):
        self.calls.append(("put",args))
        r=self.writes.pop(0)
        if isinstance(r,Exception):
            raise r
        if r=="ack":
            return response(200,{"content":{"sha":blob_sha(args["json"]["content"])}})
        return r

class DurableReadbackTests(TestCase):
    def build(self,reads=(),writes=()):
        c=Client(reads,writes)
        waits=[]
        return c,DurableCAS(c,"fixture","branch",Denied,sleep=waits.append),waits

    def test_transient_reads_recover_without_second_write(self):
        c,g,delay=self.build([OSError(),response(503),blob(b'{"rows": [1]}')],["ack"])
        old=blob(b"{}").json()["sha"]
        g.save(old,dict(rows=[1]))
        self.assertEqual(g.read()[1],{"rows":[1]})
        self.assertEqual(len(delay),2)
        self.assertEqual([method for method,_ in c.calls],["put","get","get","get"])
        self.assertEqual(c.calls[-1][1]["headers"]["Pragma"],"no-cache")

    def test_stale_reads_do_not_authorize_send(self):
        stale=blob(b"{}")
        c,g,delay=self.build([stale]*3,["ack"])
        g.save(stale.json()["sha"],dict(rows=[1]))
        with self.assertRaisesRegex(Denied,"ledger_read_stale_after_cas"):
            g.read()
        self.assertEqual(len(delay),2)
        self.assertEqual(sum(m=="put" for m,_ in c.calls),1)

    def test_uncertain_write_has_no_retry_or_claimed_receipt(self):
        c,g,_=self.build([], [OSError(), "ack"])
        with self.assertRaisesRegex(Denied,"ledger_write_transport"):
            g.save("a"*40,dict(rows=[1]))
        self.assertEqual(len(c.calls),1)
        self.assertIsNone(g.expected_readback)

    def test_invalid_receipt_and_long_throttle_deny(self):
        c,g,_=self.build([response(429,headers={"Retry-After":"20"})],[response(200,{"content":{"sha":"a"*40}})])
        with self.assertRaisesRegex(Denied,"ledger_write_invalid_receipt"):
            g.save("a"*40,dict(rows=[1]))
        with self.assertRaisesRegex(Denied,"ledger_read_http_429"):
            g.read()
        self.assertEqual(len(c.calls),2)

    def test_malformed_or_mismatched_blob_rejected(self):
        bad=blob(b"{}").json()
        bad["sha"]="f"*40
        c,g,delay=self.build([response(200,bad)])
        with self.assertRaisesRegex(Denied,"ledger_read_invalid_payload"):
            g.read()
        self.assertEqual(delay,[])

    def test_coded_reason_no_secret_output(self):
        self.assertEqual(reason(Denied("ledger_write_http_403"),Denied),"ledger_write_http_403")
        self.assertEqual(reason(Denied("Secret or sensitive raw response"),Denied),"Denied")
