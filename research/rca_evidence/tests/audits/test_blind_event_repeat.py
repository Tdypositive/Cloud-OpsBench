import unittest

from blind_event_repeat import digest, prompt_id, reverse, documents


class Repeat(unittest.TestCase):
    def setUp(self):
        self.bank = [(prompt_id(x),x) for x in "cabde"]
        self.slots = [digest(x) for _,x in self.bank]
        self.panel = [dict(prompts=["e","d"], status="ordered"),
                      dict(prompts=["c","c"], status="no_pair"),
                      dict(prompts=["a","b"], status="ordered")]

    def call(self):
        return reverse(self.panel,self.bank,[p for _,p in self.bank],self.slots)

    def test_reverse_by_source_order(self):
        panel,bank,values = self.call()
        self.assertEqual(panel,[self.panel[2],self.panel[0]])
        self.assertEqual(values,list("baed"))
        self.assertEqual(bank,[self.bank[i] for i in [2,1,4,3]])

    def test_drift(self):
        self.slots.reverse()
        with self.assertRaises(ValueError):
            self.call()

    def test_duplicate(self):
        self.panel.append(self.panel[0])
        with self.assertRaises(ValueError):
            self.call()

    def test_unassigned(self):
        self.panel.pop()
        with self.assertRaises(ValueError):
            self.call()

    def test_excess_and_reuse(self):
        for items in (list(range(25)), [0]*24):
            with self.assertRaises(ValueError):
                documents(items, "1"*40, "2"*64)


if __name__ == "__main__":
    unittest.main()
