import unittest
from unittest.mock import patch
import json
from rpc_pair_audit import client_file,selective


class RPCSelection(unittest.TestCase):
    def test_unique(self):
        raw=json.dumps(dict(service="edge",root="code/edge",files=[
            dict(path="wire.go",description="RPC client implementation"),
            dict(path="handlers.go",description="HTTP handlers")]))
        self.assertEqual(client_file(raw,"edge"),"wire.go")
        self.assertIsNone(client_file(raw,"other"))

    def test_ambiguous(self):
        raw=json.dumps(dict(service="edge",root="code/edge",files=[
            dict(path=p,description="gRPC client wrappers") for p in ("a.go","b.go")]))
        self.assertIsNone(client_file(raw,"edge"))

    def test_no_extra_read(self):
        with patch("rpc_pair_audit.pair") as pair:
            for state in (dict(status="unverified"),dict(status="observed",target_effect=True)):
                self.assertIsNone(selective(None,None,None,state))
            pair.assert_not_called()

    def test_unconfirmed(self):
        with patch("rpc_pair_audit.pair") as pair:
            selective(None,None,None,dict(status="observed",target_effect=False))
            pair.assert_called_once()
