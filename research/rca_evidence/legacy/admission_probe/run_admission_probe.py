"""Opt-in admission micro-experiments; never supply injection labels to ASRS."""
import argparse
import json
import re
import subprocess
import time
from pathlib import Path

from capture_rival_snapshot import capture, digest
from correlate_rival_attempt import correlate


CASES = {
    'E0': (), 'E1': ('pods',), 'E2': ('requests.cpu',),
    'E3': ('requests.memory',), 'E4': ('serviceaccount',),
    'E5': ('pods', 'requests.cpu'), 'E6': ('pods', 'requests.memory'),
    'E7': ('pods', 'serviceaccount'),
}


def design(case, run_id):
    if not re.fullmatch(r'[a-z0-9][a-z0-9-]{0,31}', run_id) or run_id.endswith('-'):
        raise ValueError('run-id must be a short DNS label')
    faults = CASES[case]
    ns = 'rca-rival-' + run_id
    hard = {'pods': '1', 'requests.cpu': '100m', 'requests.memory': '64Mi'}
    hard.update({key: '0' for key in faults if key in hard})
    def obj(kind, name, **fields):
        return dict(apiVersion='v1', kind=kind, metadata={'name': name, 'namespace': ns}, **fields)
    quota = obj('ResourceQuota', 'probe-quota', spec={'hard': hard})
    account = obj('ServiceAccount', 'probe-account', automountServiceAccountToken=False)
    pod = obj('Pod', 'probe', spec={
        'serviceAccountName': 'probe-account', 'automountServiceAccountToken': False,
        'schedulingGates': [{'name': 'rca.example.org/hold'}], 'restartPolicy': 'Never',
        'containers': [{'name': 'probe', 'image': 'registry.k8s.io/pause:3.10',
                        'resources': {'requests': {'cpu': '100m', 'memory': '64Mi'},
                                      'limits': {'cpu': '100m', 'memory': '64Mi'}},
                        'securityContext': {'allowPrivilegeEscalation': False,
                                            'capabilities': {'drop': ['ALL']},
                                            'runAsNonRoot': True}}],
        'securityContext': {'runAsNonRoot': True, 'seccompProfile': {'type': 'RuntimeDefault'}},
    })
    return {'namespace': ns, 'quota': quota, 'account': None if 'serviceaccount' in faults else account,
            'pod': pod, 'truth': list(faults)}


def save(path, value):
    with path.open('x', encoding='utf-8') as f:
        json.dump(value, f, indent=2, sort_keys=True)
        f.write('\n')


def quota_ready(row, hard):
    status = row.get('status', {})
    return (row.get('spec', {}).get('hard') == hard and status.get('hard') == hard
            and status.get('used') == dict.fromkeys(hard, '0'))


def verify_before(snapshot, experiment, namespace_uid):
    quotas = snapshot['resourcequotas']['items']
    accounts = snapshot['serviceaccounts']['items']
    if (snapshot['anchors']['namespace']['uid'] != namespace_uid
            or len(quotas) != 1 or quotas[0]['metadata']['name'] != 'probe-quota'
            or not quota_ready(quotas[0], experiment['quota']['spec']['hard'])
            or quotas[0]['spec'].get('scopes') or quotas[0]['spec'].get('scopeSelector')):
        raise ValueError('unexpected pre-probe quota state')
    present = any(row['metadata']['name'] == 'probe-account' for row in accounts)
    if present != (experiment['account'] is not None):
        raise ValueError('unexpected pre-probe account state')


def run(case, run_id, context, output, *, invoke=subprocess.run, wait=time.sleep):
    exp = design(case, run_id)
    ns = exp['namespace']
    def call(args, body=None, check=True):
        return invoke(['kubectl', '--context', context, '--request-timeout=30s', *args],
                      input=None if body is None else json.dumps(body), text=True,
                      capture_output=True, timeout=40, check=check)
    def read(path):
        return json.loads(call(['get', '--raw', path]).stdout)
    def create(obj):
        return json.loads(call(['create', '-f', '-', '-o', 'json'], obj).stdout)
    version = json.loads(call(['version', '-o', 'json']).stdout)['serverVersion']
    if (int(version['major']), int(re.match(r'\d+', version['minor'])[0])) < (1, 30):
        raise ValueError('requires stable Pod scheduling gates (Kubernetes >= 1.30)')
    output.mkdir(parents=True, exist_ok=False)
    save(output / 'design.json', {'case': case, 'injected_faults': exp['truth'], 'namespace': ns})
    save(output / 'server-version.json', version)
    # create, never apply or reuse a pre-existing namespace; no automatic deletion.
    namespace = create({'apiVersion': 'v1', 'kind': 'Namespace', 'metadata': {'name': ns}})
    uid = namespace['metadata']['uid']
    if exp['account'] is not None:
        create(exp['account'])
    create(exp['quota'])
    for _ in range(60):
        if quota_ready(read('/api/v1/namespaces/' + ns + '/resourcequotas/probe-quota'),
                       exp['quota']['spec']['hard']):
            break
        wait(1)
    else:
        raise RuntimeError('quota status not initialized; no Pod request sent')
    before = capture(read, ns, run_id, 'before', context)
    verify_before(before, exp, uid)
    save(output / 'before.json', before)
    save(output / 'pod-request.json', exp['pod'])
    # Raw POST avoids client-side dry-run or discovery transformations. No retries:
    # an uncertain transport result must not generate another attempt.
    response = call(['create', '--raw', '/api/v1/namespaces/' + ns + '/pods', '-f', '-'],
                    exp['pod'], check=False)
    save(output / 'transport.json', {'exit_code': response.returncode,
                                     'qualification': 'not_an_admission_receipt'})
    after = capture(read, ns, run_id, 'after', context)
    save(output / 'after.json', after)
    return ns


def associate(output, events):
    def load(name):
        return json.loads((output / name).read_text(encoding='utf-8'))
    before, after, pod = load('before.json'), load('after.json'), load('pod-request.json')
    ns, name = pod['metadata']['namespace'], pod['metadata']['name']
    # Match the exact submitted body and scope. A second matching attempt, a
    # missing audit body, or a changed body must fail closed.
    candidates = [e for e in events if e.get('stage') == 'ResponseComplete'
                  and e.get('verb') == 'create' and e.get('objectRef', {}).get('resource') == 'pods'
                  and e['objectRef'].get('namespace') == ns]
    ids = {e.get('auditID') for e in candidates if e.get('requestObject') == pod
           and e['objectRef'].get('name', name) == name}
    if len(ids) != 1 or not next(iter(ids)):
        raise ValueError('no unique exact-body Pod audit identity')
    result = correlate(before, after, candidates, next(iter(ids)))
    save(output / 'association.json', result)
    return result


def main():
    p = argparse.ArgumentParser(description=__doc__)
    subs = p.add_subparsers(dest='command', required=True)
    probe = subs.add_parser('probe')
    probe.add_argument('--case', choices=CASES, required=True)
    for key in ('run-id', 'context', 'out'):
        probe.add_argument('--' + key, required=True)
    probe.add_argument('--execute', action='store_true', help='create resources in a fresh disposable namespace')
    assoc = subs.add_parser('associate')
    assoc.add_argument('--out', required=True)
    assoc.add_argument('--audit', required=True)
    args = p.parse_args()
    if args.command == 'probe':
        if not args.execute:
            print(json.dumps(design(args.case, args.run_id), indent=2))
            return
        print(run(args.case, args.run_id, args.context, Path(args.out)))
    else:
        with open(args.audit, encoding='utf-8') as f:
            result = associate(Path(args.out), (json.loads(line) for line in f if line.strip()))
        print(result['qualification'])


if __name__ == '__main__':
    main()
