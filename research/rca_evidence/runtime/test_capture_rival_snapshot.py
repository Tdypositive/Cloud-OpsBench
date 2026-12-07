import unittest
from capture_rival_snapshot import capture, digest, inventory


def obj(name, namespace='demo'):
    return {'metadata': {'name': name, 'namespace': namespace, 'uid': name, 'resourceVersion': '1'},
            'spec': {'hard': {'pods': '0'}, 'scopes': ['BestEffort']}, 'status': {'used': {'pods': '0'}}}


def page(items, rv='7', token=''):
    return {'metadata': {'resourceVersion': rv, 'continue': token}, 'items': items}


class CaptureTest(unittest.TestCase):
    def test_pagination(self):
        replies = iter([page([obj('a')], token='a+b'), page([obj('b')])])
        paths = []
        def read(path):
            paths.append(path)
            return next(replies)
        result = inventory(read, 'demo', 'resourcequotas')
        self.assertEqual(result['pages'], 2)
        self.assertEqual(len(result['items']), 2)
        self.assertIn('continue=a%2Bb', paths[1])
        self.assertEqual(result['items'][0]['spec']['scopes'], ['BestEffort'])

    def test_inconsistent_version(self):
        replies = iter([page([], token='next'), page([], rv='8')])
        with self.assertRaises(ValueError):
            inventory(lambda _: next(replies), 'demo', 'resourcequotas')

    def test_repeated_token(self):
        with self.assertRaises(ValueError):
            inventory(lambda _: page([], token='next'), 'demo', 'resourcequotas')

    def test_wrong_namespace(self):
        with self.assertRaises(ValueError):
            inventory(lambda _: page([obj('a', 'other')]), 'demo', 'resourcequotas')

    def test_duplicate(self):
        with self.assertRaises(ValueError):
            inventory(lambda _: page([obj('a'), obj('a')]), 'demo', 'resourcequotas')

    def test_empty_inventory(self):
        self.assertEqual(inventory(lambda _: page([]), 'demo', 'serviceaccounts')['items'], [])

    def test_capture_and_redaction(self):
        def read(path):
            if '?' not in path:
                return obj(path.rsplit('/', 1)[-1])
            if 'serviceaccounts' in path:
                return page([dict(obj('default'), secrets=[{'name': 'secret'}])])
            return page([obj('cap')])
        result = capture(read, 'demo', 'new-run', 'before', 'test-context')
        self.assertEqual(result['qualification'], 'snapshot_only')
        self.assertEqual(set(result['serviceaccounts']['items'][0]), {'metadata'})
        checksum = result.pop('sha256')
        self.assertEqual(checksum, digest(result))

    def test_namespace_replaced(self):
        replies = iter([obj('system'), obj('demo'), page([]), page([]), obj('system'), obj('other')])
        with self.assertRaises(ValueError):
            capture(lambda _: next(replies), 'demo', 'new-run', 'after', 'test-context')


if __name__ == '__main__':
    unittest.main()
