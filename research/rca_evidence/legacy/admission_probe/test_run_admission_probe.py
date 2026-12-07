import json
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock

from run_admission_probe import CASES, associate, design, quota_ready, run, save, verify_before
from capture_rival_snapshot import digest
from test_correlate_rival_attempt import snapshot, event


class ProbeTest(unittest.TestCase):
    def test_fault_matrix(self):
        for case, faults in CASES.items():
            with self.subTest(case=case):
                exp = design(case, 'trial')
                self.assertEqual(set(exp['truth']), set(faults))
                self.assertEqual(exp['account'] is None, 'serviceaccount' in faults)
                self.assertEqual({k for k, v in exp['quota']['spec']['hard'].items() if v == '0'},
                                 set(faults) - {'serviceaccount'})
                self.assertEqual(exp['pod'], design('E0', 'trial')['pod'])
                self.assertFalse(exp['pod']['spec']['automountServiceAccountToken'])
                self.assertTrue(exp['pod']['spec']['schedulingGates'])

    def test_invalid_scope(self):
        for name in ('../prod', 'PROD', '', 'x-' , 'x'*33):
            with self.assertRaises(ValueError):
                design('E0', name)

    def test_uninitialized_quota(self):
        hard = {'pods': '0'}
        self.assertFalse(quota_ready({'spec': {'hard': hard}}, hard))
        self.assertFalse(quota_ready({'spec': {'hard': hard}, 'status': {'hard': hard}}, hard))

    def test_scope_and_unexpected_inventory(self):
        exp = design('E1', 'trial')
        q = exp['quota']
        q['status'] = {'hard': q['spec']['hard'], 'used': dict.fromkeys(q['spec']['hard'], '0')}
        s = {'anchors': {'namespace': {'uid': 'ns'}}, 'resourcequotas': {'items': [q]},
             'serviceaccounts': {'items': [exp['account']]}}
        verify_before(s, exp, 'ns')
        with self.assertRaises(ValueError):
            verify_before(s, exp, 'different')
        s['resourcequotas']['items'].append(q)
        with self.assertRaises(ValueError):
            verify_before(s, exp, 'ns')

    def test_existing_namespace_stops_before_pod(self):
        import subprocess
        with tempfile.TemporaryDirectory() as d:
            invoke = Mock(side_effect=[SimpleNamespace(stdout=json.dumps({'serverVersion': {'major': '1', 'minor': '32'}})),
                                       subprocess.CalledProcessError(1, 'kubectl')])
            with self.assertRaises(subprocess.CalledProcessError):
                run('E0', 'trial', 'ctx', Path(d)/'out', invoke=invoke)
            self.assertEqual(invoke.call_count, 2)

    def test_old_server_no_writes(self):
        invoke = Mock(return_value=SimpleNamespace(stdout=json.dumps({'serverVersion': {'major': '1', 'minor': '29'}})))
        with tempfile.TemporaryDirectory() as d:
            with self.assertRaises(ValueError):
                run('E0', 'trial', 'ctx', Path(d)/'out', invoke=invoke)
        self.assertEqual(invoke.call_count, 1)

    def test_real_workflow_fake_api(self):
        exp = design('E5', 'trial')
        ns = exp['namespace']
        q = exp['quota']
        q['metadata'].update(uid='quota', resourceVersion='1')
        q['status'] = {'hard': q['spec']['hard'], 'used': dict.fromkeys(q['spec']['hard'], '0')}
        account = exp['account']
        account['metadata'].update(uid='sa', resourceVersion='1')
        commands = []
        def invoke(cmd, **kw):
            commands.append(cmd)
            if 'version' in cmd:
                obj = {'serverVersion': {'major': '1', 'minor': '32'}}
            elif 'create' in cmd:
                if '--raw' in cmd:
                    self.assertEqual(json.loads(kw['input']), exp['pod'])
                    self.assertFalse(kw['check'])
                    return SimpleNamespace(returncode=1, stdout='', stderr='rejected')
                obj = json.loads(kw['input'])
                obj['metadata']['uid'] = 'ns'
            elif 'resourcequotas?' in cmd[-1]:
                obj = {'metadata': {'resourceVersion': '7'}, 'items': [q]}
            elif 'serviceaccounts?' in cmd[-1]:
                obj = {'metadata': {'resourceVersion': '8'}, 'items': [account]}
            elif cmd[-1].endswith('probe-quota'):
                obj = q
            else:
                obj = {'metadata': {'name': cmd[-1].rsplit('/', 1)[-1], 'uid': 'ns'}}
            return SimpleNamespace(stdout=json.dumps(obj), returncode=0)
        with tempfile.TemporaryDirectory() as d:
            out = Path(d)/'out'
            self.assertEqual(run('E5', 'trial', 'ctx', out, invoke=invoke), ns)
            self.assertEqual(sum('create' in c and '--raw' in c for c in commands), 1)
            self.assertTrue((out/'after.json').is_file())
            self.assertNotIn('truth', json.loads((out/'before.json').read_text()))
            self.assertEqual(json.loads((out/'transport.json').read_text())['exit_code'], 1)

    def test_exact_body_association(self):
        with tempfile.TemporaryDirectory() as d:
            out = Path(d)
            row = event()
            row['requestObject']['metadata']['namespace'] = 'demo'
            save(out/'pod-request.json', row['requestObject'])
            save(out/'before.json', snapshot('before', 1))
            save(out/'after.json', snapshot('after', 4))
            changed = json.loads(json.dumps(row))
            changed['requestObject']['metadata']['name'] = 'wrong'
            with self.assertRaises(ValueError):
                associate(out, [changed])
            other = dict(row, auditID='other')
            with self.assertRaises(ValueError):
                associate(out, [row, other])
            self.assertEqual(associate(out, [row])['qualification'], 'provisional_only')


if __name__ == '__main__':
    unittest.main()
