"""Associate new inventory snapshots with one Pod create audit event, provisionally."""
import argparse
import json
from datetime import datetime
from urllib.parse import parse_qs, urlsplit

from capture_rival_snapshot import digest


def instant(value):
    result = datetime.fromisoformat(value.replace('Z', '+00:00'))
    if result.tzinfo is None:
        raise ValueError('timestamp lacks timezone')
    return result


def checked(snapshot, phase):
    body = {k: v for k, v in snapshot.items() if k != 'sha256'}
    if (snapshot.get('sha256') != digest(body) or body.get('schema') != 'rival-inventory-v1'
            or body.get('phase') != phase or body.get('qualification') != 'snapshot_only'
            or not all(body[k].get('complete') is True for k in ('resourcequotas', 'serviceaccounts'))):
        raise ValueError('invalid inventory snapshot')
    if instant(body['started_at']) > instant(body['finished_at']):
        raise ValueError('invalid snapshot interval')
    return body


def request_projection(event, namespace):
    obj = event.get('requestObject')
    if obj is None:
        return None
    meta, spec = obj['metadata'], obj['spec']
    if obj.get('kind') != 'Pod' or meta.get('namespace', namespace) != namespace:
        raise ValueError('request object does not match Pod scope')
    fields = ('serviceAccountName', 'serviceAccount', 'overhead', 'resources', 'runtimeClassName',
              'priorityClassName', 'activeDeadlineSeconds', 'affinity')
    result = {key: spec[key] for key in fields if key in spec}
    for key in ('containers', 'initContainers', 'ephemeralContainers'):
        result[key] = [{k: c[k] for k in ('name', 'resources', 'restartPolicy') if k in c}
                       for c in spec.get(key, [])]
    result['pod'] = {k: meta[k] for k in ('name', 'generateName', 'ownerReferences') if k in meta}
    return result


def correlate(before, after, events, audit_id):
    b, a = checked(before, 'before'), checked(after, 'after')
    for key in ('capture', 'namespace', 'context'):
        if not b[key] or b[key] != a[key]:
            raise ValueError('snapshot scope mismatch')
    for key in ('cluster', 'namespace'):
        if not b['anchors'][key]['uid'] or b['anchors'][key]['uid'] != a['anchors'][key]['uid']:
            raise ValueError('snapshot identity mismatch')
    matches = {digest(e): e for e in events if e.get('auditID') == audit_id and e.get('stage') == 'ResponseComplete'}
    if not audit_id or len(matches) != 1:
        raise ValueError('missing or conflicting completed audit event')
    event_hash, event = next(iter(matches.items()))
    ref, uri = event['objectRef'], urlsplit(event['requestURI'])
    ns = b['namespace']
    if (event.get('verb') != 'create' or ref.get('resource') != 'pods' or ref.get('subresource')
            or ref.get('namespace') != ns or uri.path != '/api/v1/namespaces/' + ns + '/pods'
            or 'dryRun' in parse_qs(uri.query, keep_blank_values=True)):
        raise ValueError('not a matching live Pod create request')
    received, finished = instant(event['requestReceivedTimestamp']), instant(event['stageTimestamp'])
    if not instant(b['finished_at']) <= received <= finished <= instant(a['started_at']):
        raise ValueError('audit event outside snapshot bracket')
    code = event['responseStatus']['code']
    if type(code) is not int or not 100 <= code <= 599:
        raise ValueError('invalid audit response code')
    result = {'schema': 'rival-attempt-association-v1', 'capture': b['capture'], 'namespace': ns,
              'audit_id': audit_id, 'audit_event_sha256': event_hash, 'http_status': code,
              'received_at': event['requestReceivedTimestamp'], 'completed_at': event['stageTimestamp'],
              'before_sha256': before['sha256'], 'after_sha256': after['sha256'],
              'pre_admission_request': request_projection(event, ns), 'qualification': 'provisional_only',
              'unverified': ['audit_cluster_provenance', 'clock_alignment', 'admission_time_state',
                             'effective_pod_after_mutation', 'applicable_quota_evaluation']}
    return dict(result, sha256=digest(result))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for arg in ('before', 'after', 'audit', 'audit-id', 'out'):
        parser.add_argument('--' + arg, required=True)
    args = parser.parse_args()
    with open(args.before, encoding='utf-8') as f:
        before = json.load(f)
    with open(args.after, encoding='utf-8') as f:
        after = json.load(f)
    with open(args.audit, encoding='utf-8') as f:
        result = correlate(before, after, (json.loads(line) for line in f if line.strip()), args.audit_id)
    with open(args.out, 'x', encoding='utf-8') as f:
        json.dump(result, f, indent=2, sort_keys=True)
        f.write('\n')


if __name__ == '__main__':
    main()
