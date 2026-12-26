import unittest
from quiet_decision import schedule, fingerprint, documents
from branch_ledger import Denied


class Decision(unittest.TestCase):
    def setUp(self):
        self.rows=[dict(plain="case"+str(i),msg=" evidence",history="not included") for i in range(13)]

    def test_alternation_and_delta(self):
        panel,bank,batch=schedule(self.rows)
        self.assertEqual(len(batch),26)
        for i,r in enumerate(panel):
            texts=[p["messages"][0]["content"] for p in batch[2*i:2*i+2]]
            expected=[r["plain"],r["plain"]+r["msg"]]
            self.assertEqual(texts,expected[::-1] if i%2 else expected)
            self.assertEqual(texts,[p[1] for p in bank[2*i:2*i+2]])

    def test_blind_to_labels_and_order(self):
        _,_,a=schedule(self.rows)
        _,_,b=schedule([dict(r,history="changed",truth="ignored") for r in self.rows[::-1]])
        self.assertEqual(fingerprint(a),fingerprint(b))
        self.assertNotEqual(fingerprint(a),fingerprint(a[::-1]))

    def test_duplicates(self):
        with self.assertRaises(Denied):
            schedule(self.rows*2)

    def test_unregistered_input(self):
        with self.assertRaises(Denied):
            documents(schedule(self.rows)[2],"a"*40,"b"*64)
