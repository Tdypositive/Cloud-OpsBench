"""Read-target discovery never promotes causal findings."""
import unittest
from types import SimpleNamespace
from pydantic import BaseModel
import test_asrs_workload
import test_asrs_performance
from cdea_workload_discovery import workload_discovery
from advisor_plan import candidate_choices
from asrs_snapshot import evaluate_snapshot_candidates
from asrs_bounded import graded_decide
from asrs_performance import performance_conditions
from cdea import advice_decision


class Describe(BaseModel):
    namespace: str
    resource_type: str
    name: str


class Inventory(BaseModel):
    namespace: str
    resource_type: str


class DiscoveryTest(unittest.TestCase):
    def setUp(self):
        self.f=test_asrs_workload.WorkloadTest()
        self.f.setUp()
        self.registry={"DescribeResource":SimpleNamespace(args_schema=Describe),
                       "GetResources":SimpleNamespace(args_schema=Inventory)}

    def append(self,tool,args,raw):
        self.f.ledger.append(SimpleNamespace(step_id=len(self.f.ledger.entries)+1,action_type="tool",
            action_name=tool,action_input=args,observation=raw,error=None))

    def offers(self,remaining=50):
        return workload_discovery(self.f.ledger,self.registry,remaining)

    def deployment(self):
        self.f.append("deployments","app","Name: app\nNamespace: demo\nNewReplicaSet: app-rs (1/1 replicas created)\n")

    def inventory(self,names=("app-rs-p",)):
        self.append("GetResources",{"namespace":"demo","resource_type":"pods"},
                    "NAME READY STATUS RESTARTS AGE\n"+"\n".join(n+" 1/1 Running 0 1m" for n in names))

    def alerts(self):
        self.append("GetAlerts",{},str(test_asrs_performance.PerformanceTest().sample()))

    def test_service_first_reaches_existing_local_validator(self):
        self.f.service(proto="UDP")
        self.assertEqual(self.offers(0),self.offers())
        self.assertEqual(self.offers()[0][0].arguments["name"],"app")
        self.deployment()
        self.assertEqual(self.offers()[0][0].tool,"GetResources")
        self.inventory()
        self.assertEqual(self.offers()[0][0].arguments["name"],self.f.name)
        self.f.append("pods",self.f.name,self.f.running)
        self.assertEqual(self.offers(),[])
        rows=evaluate_snapshot_candidates(self.f.ledger,[],None,{})
        question,checks,_=candidate_choices(rows,self.f.ledger,self.registry,50)
        self.assertEqual(checks[0].arguments["name"],"app-rs")
        self.f.append("replicasets","app-rs","Name: app-rs\nNamespace: demo\nControlled By: Deployment/app\n")
        rows=evaluate_snapshot_candidates(self.f.ledger,[],None,{})
        lead=test_asrs_workload.PROTOCOL+"@app/app"
        gate=graded_decide(rows,proposed=lead,format_valid=True,remaining_tools=0,remaining_models=0)
        self.assertEqual(gate["decision"],"accept")
        self.assertEqual(gate["conditions"][lead]["X"],"unknown")

    def test_service_conflict_ambiguous_pod_and_unavailable_read(self):
        self.f.service()
        self.f.service(proto="UDP")
        self.assertEqual(self.offers(),[])
        self.setUp()
        self.f.service()
        self.deployment()
        self.inventory(("app-rs-p","app-rs-q"))
        self.assertEqual(self.offers(),[])
        self.setUp()
        self.f.service()
        self.f.append("deployments","app","Connection failed")
        self.assertEqual(self.offers(),[])

    def test_performance_alert_requires_scoped_identity_and_never_promotes(self):
        self.alerts()
        self.assertEqual(self.offers(),[])
        self.append("GetResources",{"resource_type":"deployments","namespace":"demo"},
                    "NAME READY UP-TO-DATE AVAILABLE AGE\napp 1/1 1 1 2m")
        ((check,refs),)=self.offers()
        self.assertEqual(check.arguments["name"],"app")
        self.assertEqual(refs,{1,2})
        self.deployment()
        self.inventory()
        self.f.append("pods",self.f.name,self.f.running)
        self.assertEqual(self.offers()[0][0].arguments["name"],"app-rs")
        self.f.append("replicasets","app-rs","Name: app-rs\nNamespace: demo\nControlled By: Deployment/app\n")
        self.assertEqual(self.offers(),[])
        c,info=performance_conditions(self.f.ledger,{"root_cause":"pod_cpu_overload","fault_object":"app/app"})
        self.assertTrue(all(v=="unknown" for v in c.conditions.values()))

    def test_conflicting_alerts_and_cross_namespace_do_not_create_targets(self):
        self.alerts()
        self.append("GetResources",{"namespace":"other","resource_type":"deployments"},
                    "NAME READY\napp 1/1")
        self.assertEqual(self.offers(),[])
        self.append("GetResources",{"namespace":"demo","resource_type":"deployments"},
                    "NAME READY\napp 1/1")
        other=test_asrs_performance.PerformanceTest().sample()
        other["alerts"][0]["evidence"]=["THROUGHPUT_DROP [RPS] | different"]
        self.append("GetAlerts",{},str(other))
        self.assertEqual(self.offers(),[])


if __name__=="__main__":
    unittest.main()
