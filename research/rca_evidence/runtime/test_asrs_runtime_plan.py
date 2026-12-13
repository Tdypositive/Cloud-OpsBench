import json
import unittest
from types import SimpleNamespace as NS
from datetime import datetime

from asrs_runtime_plan import registered_plan, execute_planned_read


class RuntimePlanTest(unittest.TestCase):
    def setUp(self):
        self.ledger = NS(namespace='ns', rows={
            'ReadReport': [(NS(id=1), dict(namespace='ns', request_id='r', target='app',
                 capture='c', window_start='2026-12-07T00:00:00Z', window_end='2026-12-07T00:01:00Z'))],
            'ReadObservedBackend': [(NS(id=2), {})],
            'GetRequestAudit': [(NS(id=3, arguments={'request_id':'r','namespace':'ns'}),
                dict(namespace='ns', request_id='r', application='app', capture='c', observation_id='q',
                     timestamp='2026-12-07T00:00:30Z', http_status=503))]})
        self.registry = dict.fromkeys(('GetRequestAudit','GetAdmissionAudit','ReadHistoricalDenial'))
        self.checks = [self.check('GetRequestAudit', {'request_id':'r','namespace':'ns'}),
                       self.check('GetAdmissionAudit', {'name':'a','namespace':'ns'})]
        self.quota = NS(REQUEST_TOOL='GetRequestAudit', ATTEMPT_TOOL='GetAdmissionAudit',
                        only=lambda ledger, tool: ledger.rows.get(tool, []),
                        instant=lambda s: datetime.fromisoformat(s) if s else None,
                        read_checks=lambda ledger, finding: self.checks)
        self.details = dict(conditions={k:{'verdict':'supported' if k != 'X' else 'unknown'} for k in 'BMLX'},
                            issues=[], competitors={k:{'verdict':'unknown'} for k in
                            ('namespace_cpu_quota_exceeded','namespace_memory_quota_exceeded','missing_service_account')},
                            exclusion_status='competitor_universe_not_validated')
        self.rejected = set()

    @staticmethod
    def check(tool, args):
        return NS(tool=tool, args=args, wire=lambda: {'tool':tool,'arguments':args})

    def run_plan(self, remaining=3):
        return registered_plan(self.ledger,self.quota,self.registry,NS(),self.details,remaining,
            select_check=lambda offered, ledger, registry: (None,[x for x in offered if x['tool'] in registry and x['tool'] not in self.rejected]),
            validated_arguments=lambda tool,args,registry,ns: args if tool in registry and args.get('namespace')==ns else None,
            action_key=lambda tool,args: (tool,json.dumps(args,sort_keys=True)))

    def test_complete_path_no_rival_source(self):
        result=self.run_plan()
        self.assertIsNone(result['selected_action'])
        self.assertEqual(len(result['availability']),4)
        self.assertTrue(all(row['status']=='no_qualified_registered_source' for row in result['availability']))

    def test_missing_admission_can_be_read(self):
        for k in 'BML': self.details['conditions'][k]['verdict']='unknown'
        result=self.run_plan()
        self.assertEqual(result['selected_action']['tool'],'GetAdmissionAudit')
        self.assertEqual(set(result['selected_action']['nominal_goals']),{'verify:condition:'+k for k in 'BML'})

    def test_missing_request_after_mechanism(self):
        self.ledger.rows['GetRequestAudit']=[]
        for k in 'BL': self.details['conditions'][k]['verdict']='unknown'
        self.assertEqual(self.run_plan()['selected_action']['tool'],'GetRequestAudit')

    def test_admissibility_independent_of_executor(self):
        self.details['conditions']['M']['verdict']='unknown'
        self.assertEqual(self.run_plan(0), self.run_plan())
        self.assertEqual(self.run_plan(0)['selected_action']['tool'], 'GetAdmissionAudit')
        self.rejected.add('GetAdmissionAudit')
        self.assertIsNone(self.run_plan()['selected_action'])

    def test_conflict_no_independent_source(self):
        self.details['issues']=['conflicting_request_receipts']
        self.details['conditions']['M']['verdict']='unknown'
        result=self.run_plan()
        self.assertEqual(result['decision']['priority'],'conflict')
        self.assertIsNone(result['selected_action'])

    def test_missing_anchor(self):
        self.ledger.rows['ReadObservedBackend']=[]
        self.details['conditions']['M']['verdict']='unknown'
        result=self.run_plan()
        self.assertIsNone(result['selected_action'])
        self.assertEqual(next(x['status'] for x in result['availability'] if x['slot']=='verify:condition:M'), 'report_backend_anchor_required')

    def test_refuted_candidate_no_forced_search(self):
        self.details['conditions']['L']['verdict']='refuted'
        self.assertEqual(self.run_plan()['availability'],[])

class SharedReadTest(unittest.TestCase):
    def setUp(self):
        self.action = {"tool": "GetAdmissionAudit", "arguments": {"name": "a", "namespace": "ns"}}
        self.ledger = NS(entries=[])
        self.tools = NS(calls=0, remaining=1, reused={1: 7}, rejected={})
        self.tools.execute = self.real_read

    def real_read(self, tool, args):
        self.tools.calls += 1
        self.tools.remaining -= 1
        return {"observation": "actual read", "error": None}

    def append(self, ledger, tool, args, observation, error):
        ledger.entries.append({"step": -1, "tool": tool, "args": args, "observation": observation, "error": error})

    def test_read_charges_shared_budget_and_appends_once(self):
        result = execute_planned_read(self.ledger, self.tools, self.action, append=self.append)
        self.assertEqual(result["status"], "read")
        self.assertEqual(self.tools.calls, 1)
        self.assertEqual(result["receipt"], self.ledger.entries[0])
        self.assertEqual(execute_planned_read(self.ledger, self.tools, self.action, append=self.append)["status"], "budget")
        self.assertEqual(len(self.ledger.entries), 1)

    def test_reuse_does_not_append_or_pollute_native_step(self):
        def reuse(tool, args):
            self.tools.reused[2] = 1
            return {"observation": "reuse marker", "error": None}
        self.tools.execute = reuse
        self.assertEqual(execute_planned_read(self.ledger, self.tools, self.action, append=self.append)["status"], "no_new_read")
        self.assertEqual(self.tools.reused, {1: 7})
        self.assertEqual(self.ledger.entries, [])

    def test_rejection_does_not_append(self):
        def reject(tool, args):
            self.tools.rejected[2] = "invalid"
            return {"observation": None, "error": "invalid"}
        self.tools.execute = reject
        result = execute_planned_read(self.ledger, self.tools, self.action, append=self.append)
        self.assertEqual(result["status"], "no_new_read")
        self.assertEqual(result["response"]["error"], "invalid")
        self.assertEqual(self.tools.rejected, {})
        self.assertEqual(self.ledger.entries, [])


if __name__=='__main__': unittest.main()
