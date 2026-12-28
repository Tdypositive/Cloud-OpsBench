from hashlib import sha256
import json
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory
from types import SimpleNamespace as Fake
import unittest
from unittest.mock import patch

import route_cdea_live_guard as guard
from provider_reply_escrow import (EscrowError,capture,fingerprint,gpg,
                                   receive_and_escrow,usage_shape)

KEY="offline-fixture-only"
WIRE={"model":"qwen3.8-flash","messages":[{"role":"user","content":"synthetic evidence"}]}
PAIR=("boutique/synthetic/1","native_cdea_asrs")
RESP={"model":"qwen3.8-flash","usage":{"prompt_tokens":17,"completion_tokens":13,"total_tokens":30,
                                      "completion_tokens_details":{"reasoning_tokens":0}}}

def read_escrow(out):
    with TemporaryDirectory() as tmp:
        raw=subprocess.run(gpg(tmp)+["--decrypt",str(out/"provider-body.gpg")],
                 input=(KEY+"\n").encode(),stdout=subprocess.PIPE,stderr=subprocess.DEVNULL,
                 check=True,timeout=30).stdout
    h,content=raw.split(b"\n",1)
    return json.loads(h),content


class AccountingBoundary(unittest.TestCase):
    def simulate(self,body,settled):
        data=json.dumps(body,sort_keys=True).encode()
        with TemporaryDirectory() as tmp:
            out=Path(tmp)/"case"
            store=guard.FixtureCAS()
            with patch.object(guard,"freeze_identity",return_value=(PAIR,)),patch.object(guard,"allow"):
                ledger=guard.Ledger(store,{},limit=30000000,run="12345",attempt=1)
                ledger.claim()
                i=ledger.begin(PAIR)
                count=[]
                def send(payload):
                    self.assertEqual(payload,WIRE)
                    self.assertEqual(store.read()[1]["rows"],[dict(arm=0,charge=guard.RESERVE,settled=False)])
                    count.append(1)
                    return Fake(status_code=200,content=data)
                def consume(payload):
                    return receive_and_escrow(send,payload,out,KEY)
                if settled:
                    self.assertEqual(ledger.account(i,WIRE,consume,retry_count="0"),body)
                    ledger.final(i,"complete")
                    self.assertEqual(ledger.summary()["conservative_tokens"],30)
                else:
                    with self.assertRaises(guard.Denied):
                        ledger.account(i,WIRE,consume,retry_count="0")
                    self.assertEqual(ledger.summary()["requests_settled"],0)
                    self.assertEqual(ledger.summary()["conservative_tokens"],guard.RESERVE)
                    with self.assertRaises(guard.Denied):
                        ledger.account(i,WIRE,consume,retry_count="0")
                self.assertEqual(count,[1])
            meta=json.loads((out/"provider-body-meta.json").read_text())
            self.assertEqual(meta,dict(request_sha256=fingerprint(WIRE),billing_verified=False,
                           ciphertext_sha256=sha256((out/"provider-body.gpg").read_bytes()).hexdigest()))
            header,raw=read_escrow(out)
            self.assertEqual(raw,data)
            self.assertEqual(header,dict(request_sha256=fingerprint(WIRE),raw_body_sha256=sha256(data).hexdigest()))
            self.assertEqual({f.name for f in out.iterdir()},{"provider-body-meta.json","provider-body.gpg"})

    def test_verified_reply_also_escrowed(self):
        self.simulate(RESP,True)

    def test_missing_reasoning_detail_preserves_full_reservation_and_encrypted_reply(self):
        self.simulate(dict(RESP,usage=dict(prompt_tokens=17,completion_tokens=13,total_tokens=30)),False)

    def test_unexpected_model_preserves_full_reservation_and_encrypted_reply(self):
        self.simulate(dict(RESP,model="fixture-unexpected-model"),False)

    def test_invalid_json_body_can_be_recovered_without_accepting_it(self):
        with TemporaryDirectory() as tmp:
            out=Path(tmp)/"case"
            with self.assertRaises(ValueError):
                receive_and_escrow(lambda _:Fake(status_code=200,content=b"not JSON"),WIRE,out,KEY)
            self.assertEqual(read_escrow(out)[1],b"not JSON")

    def test_duplicate_never_overwrites_first_response(self):
        with TemporaryDirectory() as tmp:
            out=Path(tmp)
            m=capture(out,KEY,b"original",request_sha256=fingerprint(WIRE))
            with self.assertRaises(EscrowError):
                capture(out,KEY,b"replacement",request_sha256=fingerprint(WIRE))
            self.assertEqual(sha256((out/"provider-body.gpg").read_bytes()).hexdigest(),m["ciphertext_sha256"])

    def test_diagnostics_reveal_only_flags(self):
        x=usage_shape(dict(RESP,model="fixture-unexpected-model"),expected_model="qwen3.8-flash",
                      max_limits=(guard.IN_MAX,guard.OUT_MAX,guard.THOUGHT_MAX))
        self.assertTrue(all(type(v) is bool for v in x.values()))
        self.assertFalse(x["model_exact"])
        self.assertTrue(x["token_types_valid"])

if __name__=="__main__":
    unittest.main()
