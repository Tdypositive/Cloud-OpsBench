import unittest

from asrs_service_read_equivalence import same_service_route_read
from asrs_workload import SELECTOR
from test_asrs_workload import WorkloadTest


class ServiceReceiptEquivalenceTest(unittest.TestCase):
    def fixture(self):
        f=WorkloadTest()
        f.setUp()
        f.append("pods", f.name, f.running)
        f.owners()
        f.service(selector="application=app",endpoint="")
        return f

    def test_valid_annotation_only_change_keeps_validated_local_route_effect(self):
        f=self.fixture()
        original=f.ledger.raw(4)
        before, _=f.evaluate(SELECTOR)
        changed=original+"Annotations: app.example/display: note\n"
        f.append("services","app",changed)
        after,_=f.evaluate(SELECTOR)
        self.assertEqual(before,{"B":"supported","M":"supported","L":"supported","X":"unknown"})
        self.assertEqual(before,after)
        self.assertEqual(f.ledger.raw(4),original)
        self.assertEqual(f.ledger.raw(5),changed)

    def test_actual_selector_difference_still_conflicts(self):
        f=self.fixture()
        original=f.ledger.raw(4)
        f.append("services","app",original.replace("application=app","app=app"))
        self.assertEqual(f.evaluate(SELECTOR)[0]["B"],"conflict")

    def test_only_unambiguous_annotation_change_is_relaxed(self):
        raw=self.fixture().ledger.raw(4)
        extra=raw+"Annotations: app.example/display: note\n"
        self.assertEqual(same_service_route_read([(4,raw),(5,extra)],"demo","app"),(5,extra))
        for bad in (extra+"  duplicate indentation\n",extra+"ResourceVersion: 2\n",
                    extra+"Custom display: unknown\n",extra+"Selector: application=app\n",
                    extra.replace("TargetPort: 8080/TCP\n",""),
                    extra.replace("TargetPort: 8080/TCP","TargetPort: 8081/TCP"),
                    extra.replace("Endpoints: \n","Endpoints: 10.0.0.9:8080\n"),
                    extra.replace("Namespace: demo","Namespace: other")):
            with self.subTest(bad=bad):
                self.assertEqual(same_service_route_read([(4,raw),(5,bad)],"demo","app"),(None,None))
