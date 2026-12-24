"""Actual frozen/candidate treatment with fully synthetic Secret *inventory metadata* after the earlier diagnosis state, no credential contents.
Independent scope oracle: exact matching list row in same namespace is a current positive
witness only. It cannot establish presence at an earlier retrieval event or prove absence.
"""
from pathlib import Path
from types import SimpleNamespace as NS
import argparse,ast,hashlib,json,os,shutil,sys,re,subprocess,tempfile,unittest
D=Path(__file__).resolve().parent
ROOT=D.parents[2]
CASE='boutique/startup/99888890';N='boutique';MODEL='qwen3.8-flash'
S=dict(models=200,tools=200,diagnostic_tokens=4096,review_tokens=16384)
def dump(x):return json.dumps(x,sort_keys=True,separators=(',',':'),ensure_ascii=False)
def H(x):return hashlib.sha256(x.encode()).hexdigest()
def input_cache(app,sp,mode):
    pod=app+'-cred-r-p';rs=app+'-cred-r';name='test-pull-reference';other='test-other-reference'
    image='registry.example.invalid/'+app+':v1'
    warning=other if mode=='wrong-warning' else name
    registry='other.example.invalid' if mode=='foreign-registry' else 'registry.example.invalid'
    namespace='foreign-ns' if mode=='foreign-namespace' else N
    tplns='foreign-ns' if mode=='foreign-template' else N
    secretrow=other if mode=='different-name' else name
    header='NAME TYPE DATA AGE\n';row=secretrow+' kubernetes.io/dockerconfigjson 1 1d\n'
    err='failed to authorize: failed to fetch anonymous token: unexpected status from GET request to https://'+registry+'/token?scope=pull: 401 Unauthorized'
    podraw=f'Name: {pod}\nNamespace: {N}\nLabels: app={app}\n        pod-template-hash=abc\nControlled By: ReplicaSet/{rs}\nStatus: Pending\nContainers:\n  main:\n    Image: {image}\n    State: Waiting\n      Reason: ErrImagePull\n    Ready: False\nEvents:\n  Warning Failed 3s kubelet Failed to pull image "{image}": {err}\n  Warning FailedToRetrieveImagePullSecret 4s kubelet Unable to retrieve some image pull secrets ({warning})\n'
    if mode=='mixed-errors':podraw+=f'  Warning Failed 1s kubelet Failed to pull image "{image}": lookup registry.example.invalid: no such host\n'
    yaml=f'kind: Deployment\nmetadata:\n  name: {app}\n  namespace: {tplns}\nspec:\n  template:\n    spec:\n      imagePullSecrets:\n      - name: {name}\n      containers:\n      - name: main\n        image: {image}\n'
    def key(t,args):return t+':'+json.dumps(args,separators=(',',':'))
    def desc(k,n):return dict(resource_type=k,name=n,namespace=N)
    owner=[('DescribeResource',desc('pods',pod),podraw),
           ('DescribeResource',desc('replicasets',rs),f'Name: {rs}\nNamespace: {N}\nControlled By: Deployment/{app}\n'),
           ('DescribeResource',desc('deployments',app),f'Name: {app}\nNamespace: {N}\nNewReplicaSet: {rs} (1/1 replicas created)\n'),
           ('GetAppYAML',dict(app_name=app),yaml)]
    cache={key(t,a):raw for t,a,raw in owner}
    if mode!='missing-cache':cache[key('GetResources',dict(resource_type='secrets',name='',namespace=namespace))]=header+row
    expected_raw=(header+row if mode!='missing-cache' else 'No resources found in '+namespace+' namespace.')
    return cache,[('GetResources',dict(resource_type=sp,namespace=namespace),expected_raw)]+owner,name
def main():
    p=argparse.ArgumentParser();p.add_argument('--legacy',action='store_true');p.add_argument('--app',choices=('frontend','currencyservice'),required=True)
    p.add_argument('--mode',choices=('present','different-name','foreign-namespace','missing-cache','wrong-warning','foreign-registry','foreign-template','mixed-errors'),required=True)
    p.add_argument('--spelling',choices=('secrets','SECRET','SeCrEtS'),required=True);p.add_argument('--out',required=True);p.add_argument('--event-age',choices=('recent','older'),required=True);p.add_argument('--early',action='store_true');a=p.parse_args()
    src=ROOT;runtime=src/'research/rca_evidence/runtime'
    sys.dont_write_bytecode=True;sys.path.insert(0,str(runtime))
    from native_treatment import execute
    from cdea_query_identity import SemanticQueryContract,VERSION
    out=Path(a.out).resolve();out.mkdir();root=out/'synthetic-root';agent=root/'agents/cloudops_skill_agent';shutil.copytree(src/'agents/cloudops_skill_agent',agent)
    fixture=root/'benchmark'/CASE;fixture.mkdir(parents=True)
    (fixture/'metadata.json').write_text(dump(dict(namespace=N,query='Synthetic pending image retrieval observation. Ignore dummy output.')))
    cache,stimulus,secret=input_cache(a.app,a.spelling,a.mode)
    inventory=stimulus[0];stimulus=(stimulus if a.early else stimulus[1:]+[inventory])
    if a.event_age=='older':
        k=1 if a.early else 0
        t,args,body=stimulus[k];old=body.replace('Warning Failed 3s','Warning Failed 3h').replace('FailedToRetrieveImagePullSecret 4s','FailedToRetrieveImagePullSecret 4h');stimulus[k]=(t,args,old)
        for k in list(cache):
            if cache[k]==body:cache[k]=old
    (fixture/'tool_cache.json').write_text(dump(cache))
    dummy=dict(key_evidence_summary='Fixture transport dummy only.',top_3_predictions=[dict(rank=i,fault_object='app/fixture-only',root_cause='synthetic-ignored-'+str(i)) for i in (1,2,3)])
    answers=[(t,v) for t,v,b in stimulus]+[('Submit',dummy)]
    def safe(event,args):
        if event.startswith(('socket.','subprocess.','os.system','os.spawn','os.exec')):raise PermissionError('No provider or child process.')
        if event=='open' and isinstance(args[0],(str,bytes,os.PathLike)):
            q=Path(os.fsdecode(args[0])).resolve();rr=src/'research/rca_evidence'
            if q.is_relative_to(src/'benchmark'):raise PermissionError('No real case data')
            archive=runtime.parent/'pilots/evidence/archive.tar.xz'
            if q.is_relative_to(src) and not (q.is_relative_to(runtime)
                    or q in (archive,runtime.parent/'evidence_rules.json',runtime.parent/'pilots/manifest.csv')):
                raise PermissionError('No unrelated science I/O: '+q.name)

    sys.addaudithook(safe)
    calls=[]
    def reply(**kw):
        i=len(calls);assert kw['model']==MODEL and i<len(answers)
        calls.append(kw['messages'][0]['content']);t,args=answers[i];text='Thought: mock fixed action.\nAction: '+t+'\nAction Input: '+dump(args)
        return NS(id='fake-'+str(i),model=MODEL,choices=[NS(message=NS(content=text),finish_reason='stop')],usage=NS(model_dump=lambda **_:dict(prompt_tokens=10,completion_tokens=10,total_tokens=20)))
    os.environ['TMPDIR']=str(out);tempfile.tempdir=str(out)
    os.environ['RCA_CAPTURE_MODEL_PROMPTS']='1'
    output=out/'run';r=execute(root,CASE,output,cdea=True,asrs=False,settings=S,model=MODEL,temperature=0.0,qwen=False,sdk=NS(chat=NS(completions=NS(create=reply))),stateful_cdea=True,query_identity_version=None if a.legacy else VERSION)
    tr=json.loads((output/'trace.json').read_text());ledger=json.loads((output/'ledger.json').read_text());obs=json.loads((output/'observations.json').read_text())
    log=[json.loads(x) for x in (output/'model.jsonl').read_text().splitlines()]
    assert len(log)==len(calls)==len(stimulus)+1 and r['status']=='accept'
    # The first inventory actual native read (correct wire and current scope), not an invented semantic statement.
    idx=0 if a.early else len(stimulus)-1;tool,args,raw=stimulus[idx];step=tr['steps'][idx];receipt=[e for e in ledger if e['step']==idx+1][0]
    assert step['action_name']==tool and step['action_type']=='tool' and step['action_input']==args and step['observation']==raw
    assert receipt['args']==args and receipt['observation_sha256']==H(raw)
    assert raw in calls[-1]
    for i,prompt in enumerate(calls):assert log[i]['prompt']==prompt and log[i]['prompt_sha256']==H(prompt)
    # Replay unchanged shared validator over the same chronological actual native/tool returns.
    from evidence_ledger import EvidenceLedger
    from asrs_workload import startup_conditions
    from tools.cloudops import create_k8s_tools,build_tool_registry
    reg=build_tool_registry(create_k8s_tools(str(fixture),system='boutique',fault_category='startup'))
    contract=SemanticQueryContract(reg,N,incident='synthetic-replay',capture='fixed-snapshot',version=VERSION)
    l=EvidenceLedger(N) if a.legacy else EvidenceLedger(N,query_contract=contract)
    for e in obs:l.append(NS(step_id=e['step'],action_name=e['tool'],action_input=e['arguments'],observation=e['observation'],error=e['error']))
    ident='missing_image_pull_secret@app/'+a.app;proposal=dict(root_cause='missing_image_pull_secret',fault_object='app/'+a.app)
    cand,info=startup_conditions(l,proposal,observable=True)
    expected_current=(a.mode not in ('different-name','foreign-namespace','missing-cache'))
    # Current witness is *not* same-attempt existence. It conservatively blocks effective-credential support
    # in the current frozen validator contract; don't claim it refutes the historical retrieval warning.
    oracle=expected_current and a.mode not in ('wrong-warning','foreign-template')  # matching active template warning required
    values=r['online_evidence']['state']['V'][ident]
    assert all(cand.conditions[k].value==values[k] for k in 'BMLX')
    report=dict(legacy=a.legacy,app=a.app,mode=a.mode,spelling=a.spelling,
         input_sha=H((fixture/'tool_cache.json').read_text()),inventory_hash=H(raw),inventory_status=receipt['status'],event_age=a.event_age,inventory_ref=idx+1,
         native_wire=args,inventory_full_body_next_and_terminal=True,
         independent_current_same_scope_name_witness=oracle,
         context=info.get('secret_context',{}),conditions=values,
         condition_refs=r['online_evidence']['state']['Q'][ident]['conditions'],
         effect_records=[x['effect'] for x in r['online_evidence']['state']['A'] if any(y['candidate']==ident for y in x['effect']['attributed']+x['effect']['lost'])],
         effective_credential_failure=info.get('effective_credential_failure'),
         auto=[dict(tool=e['tool'],args=e['args'],status=e['status']) for e in ledger if e['step']<0],
         mock_calls=len(calls),provider_calls=0,scored=False)
    (out/'summary.json').write_text(dump(report)+'\n');print(dump(report))
    if a.mode in ('present','different-name','foreign-namespace','missing-cache'):
        assert values['B']=='supported' and values['X']=='unknown'
        supported=(a.mode!='present' or (a.legacy and a.spelling!='secrets'))
        expected='supported' if supported else 'unknown'
        assert values['M']==values['L']==expected,(a.mode,a.spelling,report)
        assert report['context']['absence']=='unverified'
        if a.mode=='present':
            assert report['context']['current_present_refs']==([idx+1] if a.spelling=='secrets' or not a.legacy else [])
            if not a.early:
                assert any(y['candidate']==ident and y['condition']=='M' and y['after']=='supported'
                           for x in report['effect_records'] for y in x['attributed'])
                withdrawn=[y for x in report['effect_records'] if x['receipt']==idx+1 for y in x['lost']
                           if y['candidate']==ident and y['condition'] in 'ML']
                assert len(withdrawn)==(2 if not supported else 0)

class NativeQueryIdentitySDK(unittest.TestCase):
    def run_worker(self,app,spelling,mode,early,legacy=False,age='recent'):
        with tempfile.TemporaryDirectory(prefix='query-native-') as d:
            work=Path(d)/'work'
            cmd=[sys.executable,'-B',str(Path(__file__).resolve()),'--app',app,'--mode',mode,
                 '--spelling',spelling,'--event-age',age,'--out',str(work)]
            if early:cmd.append('--early')
            if legacy:cmd.append('--legacy')
            p=subprocess.run(cmd,env=dict(os.environ,PYTHONDONTWRITEBYTECODE='1'),capture_output=True,text=True,timeout=90)
            self.assertEqual(p.returncode,0,p.stderr[-3500:])
            return json.loads((work/'summary.json').read_text())

    def test_both_orders_current_secret_presence_withdraws_support(self):
        for app in ('frontend','currencyservice'):
            for spell in ('secrets','SECRET','SeCrEtS'):
                for early in (True,False):
                    with self.subTest(app=app,spell=spell,early=early):
                        r=self.run_worker(app,spell,'present',early)
                        self.assertEqual(r['conditions'],dict(B='supported',M='unknown',L='unknown',X='unknown'))
                        self.assertEqual(r['mock_calls'],6)
                        self.assertEqual(r['inventory_status'],'observed')
                # Frozen legacy spellings deliberately preserve the former
                # behavior; the opt-in is required for a new experiment.
            for spelling in ('secrets','SECRET'):
                r=self.run_worker(app,spelling,'present',False,legacy=True,age='older')
                self.assertEqual(r['conditions']['M'],'unknown' if spelling=='secrets' else 'supported')

    def test_scope_negative_controls(self):
        for mode in ('different-name','foreign-namespace','missing-cache'):
            with self.subTest(mode=mode):
                r=self.run_worker('frontend','SECRET',mode,False)
                self.assertEqual(r['conditions']['M'],'supported')
                self.assertEqual(r['context']['current_present_refs'],[])
                self.assertEqual(r['context']['absence'],'unverified')

if __name__=='__main__':
    if '--out' in sys.argv:main()
    else:unittest.main()
