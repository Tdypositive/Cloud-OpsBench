"""Opt-in, read-only inventory capture for new quota experiments.

A list snapshot is not an admission-time receipt and must not certify ASRS X.
"""
import argparse
import hashlib
import json
import subprocess
from datetime import datetime, timezone
from urllib.parse import quote, urlencode


def now():
    return datetime.now(timezone.utc).isoformat()


def digest(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, separators=(',', ':')).encode()).hexdigest()


def identity(obj):
    meta = obj['metadata']
    return {k: meta[k] for k in ('name', 'namespace', 'uid', 'resourceVersion',
                                 'creationTimestamp', 'deletionTimestamp') if k in meta}


def inventory(read, namespace, resource):
    path = '/api/v1/namespaces/' + quote(namespace, safe='') + '/' + resource
    started = now()
    token, version, seen, items, pages = '', None, set(), {}, 0
    while True:
        params = {'limit': 200}
        if token:
            params['continue'] = token
        page = read(path + '?' + urlencode(params))
        meta = page['metadata']
        rv = meta['resourceVersion']
        if not isinstance(rv, str) or not rv or (version is not None and rv != version):
            raise ValueError('inconsistent list resourceVersion')
        version = rv
        pages += 1
        for obj in page['items']:
            ident = identity(obj)
            if ident.get('namespace') != namespace or not all(ident.get(k) for k in ('name', 'uid', 'resourceVersion')):
                raise ValueError('invalid object identity')
            if ident['name'] in items:
                raise ValueError('duplicate list object')
            row = {'metadata': ident}
            if resource == 'resourcequotas':
                row.update(spec=obj['spec'], status=obj.get('status', {}))
            items[ident['name']] = row
        token = meta.get('continue', '')
        if not token:
            break
        if token in seen:
            raise ValueError('repeated continuation token')
        seen.add(token)
    return {'started_at': started, 'finished_at': now(), 'resourceVersion': version,
            'pages': pages, 'complete': True, 'items': [items[k] for k in sorted(items)]}


def capture(read, namespace, capture_id, phase, context):
    started = now()
    def anchors():
        return {key: identity(read('/api/v1/namespaces/' + quote(name, safe='')))
                for key, name in (('cluster', 'kube-system'), ('namespace', namespace))}
    before = anchors()
    quotas = inventory(read, namespace, 'resourcequotas')
    accounts = inventory(read, namespace, 'serviceaccounts')
    after = anchors()
    for key in before:
        if not before[key].get('uid') or before[key]['uid'] != after[key].get('uid'):
            raise ValueError('namespace identity changed during capture')
    result = {'schema': 'rival-inventory-v1', 'capture': capture_id, 'phase': phase,
              'namespace': namespace, 'context': context, 'anchors': before,
              'started_at': started, 'finished_at': now(), 'resourcequotas': quotas,
              'serviceaccounts': accounts, 'qualification': 'snapshot_only'}
    return dict(result, sha256=digest(result))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for arg in ('namespace', 'capture', 'context', 'out'):
        parser.add_argument('--' + arg, required=True)
    parser.add_argument('--phase', required=True, choices=('before', 'after'))
    args = parser.parse_args()
    def read(path):
        raw = subprocess.check_output(['kubectl', '--context', args.context, '--request-timeout=30s',
                                       'get', '--raw', path], timeout=40)
        return json.loads(raw)
    result = capture(read, args.namespace, args.capture, args.phase, args.context)
    with open(args.out, 'x', encoding='utf-8') as stream:
        json.dump(result, stream, indent=2, sort_keys=True)
        stream.write('\n')


if __name__ == '__main__':
    main()
