import unittest
from copy import deepcopy
from capture_rival_snapshot import digest
from correlate_rival_attempt import correlate


def snapshot(phase, minute):
    t = f'2026-01-01T00:{minute:02d}:00Z'
    row = dict(schema='rival-inventory-v1', qualification='snapshot_only', phase=phase,
               capture='new', namespace='demo', context='ctx', started_at=t, finished_at=t,
               anchors={'cluster': {'uid': 'cluster'}, 'namespace': {'uid': 'ns'}},
               resourcequotas={'complete': True}, serviceaccounts={'complete': True})
    return dict(row, sha256=digest(row))


def event():
    return dict(auditID='id', stage='ResponseComplete', verb='create',
                objectRef={'resource': 'pods', 'namespace': 'demo'},
                requestURI='/api/v1/namespaces/demo/pods',
                requestReceivedTimestamp='2026-01-01T00:02:00Z',
                stageTimestamp='2026-01-01T00:03:00Z', responseStatus={'code': 403},
                requestObject={'kind': 'Pod', 'metadata': {'name': 'pod'}, 'spec': {
                    'containers': [{'name': 'app', 'resources': {'requests': {'cpu': '100m'}},
                                    'env': [{'name': 'secret', 'value': 'hidden'}]}]}})


class CorrelationTest(unittest.TestCase):
    def setUp(self):
        self.before, self.after = snapshot('before', 1), snapshot('after', 4)

    def match(self, rows):
        return correlate(self.before, self.after, rows, 'id')

    def test_provisional_projection(self):
        result = self.match([event(), event()])
        self.assertEqual(result['qualification'], 'provisional_only')
        self.assertIn('effective_pod_after_mutation', result['unverified'])
        self.assertNotIn('env', result['pre_admission_request']['containers'][0])
        self.assertNotIn('serviceAccountName', result['pre_admission_request'])
        self.assertEqual(result['http_status'], 403)

    def test_no_body(self):
        row = event()
        del row['requestObject']
        self.assertIsNone(self.match([row])['pre_admission_request'])

    def test_conflicting_audit(self):
        row = event()
        row['responseStatus']['code'] = 201
        with self.assertRaises(ValueError):
            self.match([event(), row])

    def test_wrong_id(self):
        row = event()
        row['auditID'] = 'other'
        with self.assertRaises(ValueError):
            self.match([row])

    def test_dry_run(self):
        row = event()
        row['requestURI'] += '?dryRun=All'
        with self.assertRaises(ValueError):
            self.match([row])

    def test_outside_window(self):
        row = event()
        row['stageTimestamp'] = '2026-01-01T00:05:00Z'
        with self.assertRaises(ValueError):
            self.match([row])

    def test_tampering(self):
        self.before['namespace'] = 'other'
        with self.assertRaises(ValueError):
            self.match([event()])

    def test_namespace_uid_mismatch(self):
        self.after = deepcopy(self.after)
        del self.after['sha256']
        self.after['anchors']['namespace']['uid'] = 'replacement'
        self.after['sha256'] = digest(self.after)
        with self.assertRaises(ValueError):
            self.match([event()])


if __name__ == '__main__':
    unittest.main()
