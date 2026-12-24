"""CDEA production validator/plan from actual native tool receipts over synthetic query caches.

A conflicting same-scope row uses a separate synthetic snapshot version by design;
native fixed Benchmark snapshots do not empirically conflict in this test.
No real case, provider, hidden labels, scoring or source changes.
"""
from pathlib import Path
from types import SimpleNamespace as NS
import argparse,copy,hashlib,json,os,sys,subprocess,tempfile,unittest,shutil
D=Path(__file__).resolve().parent
ROOT=D.parents[2]
N='boutique'
def dump(x):return json.dumps(x,sort_keys=True,separators=(',',':'),ensure_ascii=False)
def H(x):return hashlib.sha256(x.encode()).hexdigest()
def key(t,a):return t+':'+json.dumps(a,separators=(',',':'))
def main():
    p=argparse.ArgumentParser();p.add_argument('--legacy',action='store_true');p.add_argument('--out',required=True)
    a=p.parse_args();src=ROOT;folder=Path(a.out);folder.mkdir();tempfile.tempdir=str(folder)
    sys.dont_write_bytecode=True;sys.path.insert(0,str(src/'agents/cloudops_skill_agent'));sys.path.insert(0,str(src/'research/rca_evidence/runtime'))
    def safe(event,args):
        if event.startswith(('socket.','subprocess.','os.system','os.spawn','os.exec')):raise PermissionError('no provider or other process')
        if event=='open' and isinstance(args[0],(str,bytes,os.PathLike)):
            q=Path(os.fsdecode(args[0])).resolve()
            if q.is_relative_to(src/'benchmark'):raise PermissionError('no real benchmark')
    sys.addaudithook(safe)
    from tools.snapshot import normalize_resource_type
    from tools.cloudops import create_k8s_tools,build_tool_registry
    from runtime.core import ToolExecutor
    from cdea_online_state import OnlineLedger
    from cdea_query_identity import SemanticQueryContract,VERSION
    from native_cdea_acquisition import NativeCDEA
    from asrs_workload import service_conditions,recorded_endpoints_table,SELECTOR,PORT
    from asrs_node_scope import node_description_binding
    from asrs_quota_context import captured_quota_inventory
    from asrs_snapshot import capture_context
    def get_key(t,args):
        if t=='GetAppYAML':return key(t,args)
        kind=normalize_resource_type(args['resource_type']);out=dict(resource_type=kind,name=args.get('name',''))
        if kind not in {'nodes','persistentvolumes','storageclasses','namespaces'}:out['namespace']=args['namespace']
        for k in ('output_wide','show_labels','output_yaml','label_selector'):
            if args.get(k):out[k]=args[k]
        return key(t,out)
    def run(test,spec):
        case=folder/test;case.mkdir()
        rows=[]
        # Every unique snapshot version gets actual tool cache, no patched validators.
        snapshots={}
        for version,tool,args,raw in spec:
            cache=snapshots.setdefault(version,{})
            k=get_key(tool,args)
            assert k not in cache or cache[k]==raw
            cache[k]=raw
        engines={}
        for version,cache in snapshots.items():
            d=case/str(version);d.mkdir();(d/'tool_cache.json').write_text(dump(cache))
            reg=build_tool_registry(create_k8s_tools(str(d),system='boutique',fault_category='service'))
            engines[version]=(reg,ToolExecutor(reg))
        contract=SemanticQueryContract(engines[0][0],N,incident=test,capture='synthetic-fixed-snapshot',version=VERSION)
        ledger=OnlineLedger(N) if a.legacy else OnlineLedger(N,query_contract=contract)
        for version,tool,args,raw in spec:
            reg,ex=engines[version];got=ex.execute(tool,args)
            assert got['error'] is None and got['observation']==raw,(test,tool,args,got)
            ref=len(ledger.entries)+1;before=dump(args)
            ledger.append(NS(step_id=ref,action_name=tool,action_input=args,observation=raw,error=None))
            assert dump(ledger.entries[-1]['args'])==before and ledger.raw(ref)==raw
            rows.append(dict(ref=ref,tool=tool,args=args,sha256=H(raw),status=ledger.entries[-1]['status'],version=version))
        return ledger,rows,engines[0][0]
    results=[]
    for app in ('frontend','currencyservice'):
        pod=app+'-test-owner-p';rs=app+'-test-owner';other='other-synthetic'
        def desc(k,n,ns=N):return dict(resource_type=k,name=n,namespace=ns)
        def describe(k,n,b,ns=N,version=0):return (version,'DescribeResource',desc(k,n,ns),b)
        def get(k,n,b,ns=N,version=0,**extra):return (version,'GetResources',dict(resource_type=k,name=n,namespace=ns,**extra),b)
        podraw=f'Name: {pod}\nNamespace: {N}\nLabels: app={app}\n        pod-template-hash=abc\nControlled By: ReplicaSet/{rs}\nStatus: Running\nIP: 10.0.0.7\nContainers:\n  main:\n    Port: 8080/TCP\n    State: Running\n    Ready: True\n    Readiness: grpc <pod>:8080  delay=5s\nConditions:\n  Ready True\n  ContainersReady True\n'
        rsraw=f'Name: {rs}\nNamespace: {N}\nControlled By: Deployment/{app}\n'
        depraw=f'Name: {app}\nNamespace: {N}\nNewReplicaSet: {rs} (1/1 replicas created)\n'
        badrs=rsraw.replace('Deployment/'+app,'Deployment/'+other)
        baddep=depraw.replace(rs+' (',other+' (')
        mismatch=f'Name: {app}\nNamespace: {N}\nType: ClusterIP\nSelector: role=other\nPort: api 80/TCP\nTargetPort: 8080/TCP\nEndpoints: <none>\n'
        match=mismatch.replace('role=other','app='+app).replace('Endpoints: <none>','Endpoints: 10.0.0.7:8080')
        pd=describe('pods',pod,podraw);r=describe('replicasets',rs,rsraw);d=describe('deployments',app,depraw);s=describe('services',app,mismatch)
        sup=dict(B='supported',M='supported',L='supported',X='unknown')
        un=dict.fromkeys('BMLX','unknown')
        named=f'Name: {app}\nNamespace: {N}\nType: ClusterIP\nSelector: app={app}\nPort: api 80/TCP\nTargetPort: api/TCP\nEndpoints: <unknown>\n'
        tpl=f'kind: Deployment\nmetadata:\n  name: {app}\n  namespace: {N}\nspec:\n  template:\n    metadata:\n      labels:\n        app: {app}\n    spec:\n      containers:\n      - name: main\n        ports:\n        - name: grpc\n          containerPort: 8080\n'
        epempty=f'NAME ENDPOINTS AGE\n{app} <none> 8m\n'
        epfull=f'NAME ENDPOINTS AGE\n{app} 10.0.0.7:8080 8m\n'
        owner_cases=[
            ('canonical',[pd,r,d,s],'supported','supported','supported',False),
            ('lower_rs',[pd,describe('rs',rs,rsraw),d,s],'supported','supported','supported',False),
            ('upper_rs',[pd,describe('RS',rs,rsraw),d,s],'unknown','unknown','unknown',True),
            ('mixed_rs',[pd,describe('RePLiCaSeTs',rs,rsraw),d,s],'unknown','unknown','unknown',True),
            ('lower_dep',[pd,r,describe('deploy',app,depraw),s],'supported','supported','supported',False),
            ('upper_dep',[pd,r,describe('DEPLOY',app,depraw),s],'unknown','unknown','unknown',True),
            ('mixed_dep',[pd,r,describe('DePlOyMeNtS',app,depraw),s],'unknown','unknown','unknown',True),
            ('rs_conflict_same_spelling',[pd,r,describe('replicasets',rs,badrs,version=1),d,s],'conflict','unknown','unknown',False),
            ('rs_conflict_mixed_alias',[pd,r,describe('RS',rs,badrs,version=1),d,s],'supported','supported','supported',True),
            ('rs_conflict_reverse',[pd,describe('RS',rs,badrs,version=1),r,d,s],'supported','supported','supported',True),
            ('dep_conflict_same_spelling',[pd,r,d,describe('deployments',app,baddep,version=1),s],'conflict','unknown','unknown',False),
            ('dep_conflict_mixed_alias',[pd,r,d,describe('DEPLOY',app,baddep,version=1),s],'supported','supported','supported',True),
            ('dep_conflict_reverse',[pd,r,describe('DEPLOY',app,baddep,version=1),d,s],'supported','supported','supported',True),
            ('foreign_rs_conflict',[pd,r,describe('RS',rs,badrs.replace('Namespace: '+N,'Namespace: foreign'),'foreign'),d,s],'supported','supported','supported',False),
            ('different_rs_conflict',[pd,r,describe('RS',other,badrs.replace('Name: '+rs,'Name: '+other)),d,s],'supported','supported','supported',False),
            ('foreign_dep_conflict',[pd,r,d,describe('DEPLOY',app,baddep.replace('Namespace: '+N,'Namespace: foreign'),'foreign'),s],'supported','supported','supported',False),
            ('different_dep_conflict',[pd,r,d,describe('DEPLOY',other,baddep.replace('Name: '+app,'Name: '+other)),s],'supported','supported','supported',False),
            ('valid_selector_no_mechanism',[pd,r,d,describe('services',app,match)],'supported','unknown','unknown',False),
            ('wrong_owner_only',[pd,describe('replicasets',rs,badrs),d,s],'unknown','unknown','unknown',False),
            ('wrong_active_set_only',[pd,r,describe('deployments',app,baddep),s],'unknown','unknown','unknown',False)
        ]
        for tag,spec,b,m,l,defect in owner_cases:
            led,receipts,reg=run(app+'-owner-'+tag,spec)
            c,info=service_conditions(led,dict(root_cause=SELECTOR,fault_object='app/'+app))
            expected=(b,m,l)
            if not a.legacy and defect:expected=('conflict','unknown','unknown') if 'conflict' in tag else ('supported','supported','supported')
            assert tuple(x.value for x in (c.conditions['B'],c.conditions['M'],c.conditions['L']))==expected,(tag,c.conditions,expected)
            # Actual CDEA OnlineLedger state agrees and planner may request the missing identified owner.
            vals=led.state['V'].get(SELECTOR+'@app/'+app)
            assert vals=={k:v.value for k,v in c.conditions.items()}
            plans,_=NativeCDEA(led,NS(remaining=200),reg,None,{})._plan()
            offers=[dict(tool=x.tool,args=x.arguments) for x in plans[1]] if plans else []
            results.append(dict(app=app,group='owner',tag=tag,defect=defect,conditions=vals,
                positive_refs=sorted(c.binding.positive),source_conflicts=sorted(c.binding.source_conflicts),
                checks=info.get('next_checks',[]),planner_offers=offers,native_receipts=receipts))
        base=[pd,r,d,describe('services',app,named),(0,'GetAppYAML',dict(app_name=app),tpl)]
        endpoint_cases=[
            ('canonical',[get('endpoints',app,epempty)],'explicit_empty',False),
            ('lower_ep',[get('ep',app,epempty)],'explicit_empty',False),
            ('upper_ep',[get('EP',app,epempty)],'unread',True),
            ('mixed_endpoints',[get('EnDpOiNtS',app,epempty)],'unread',True),
            ('canonical_populated',[get('endpoints',app,epfull)],'not_explicitly_empty',False),
            ('upper_populated',[get('EP',app,epfull)],'unread',True),
            ('same_spelling_conflict',[get('endpoints',app,epempty),get('endpoints',app,epfull,version=1)],'unverified',False),
            ('alias_conflict',[get('endpoints',app,epempty),get('EP',app,epfull,version=1)],'explicit_empty',True),
            ('reverse_alias_conflict',[get('EP',app,epfull,version=1),get('endpoints',app,epempty)],'explicit_empty',True),
            ('different_name',[get('endpoints',app,epempty),get('EP',other,epfull.replace(app,other))],'explicit_empty',False),
            ('different_namespace',[get('endpoints',app,epempty),get('EP',app,epfull,'foreign')],'explicit_empty',False),
            ('different_view',[get('endpoints',app,epempty),get('EP',app,epempty,output_wide=True)],'explicit_empty',False),
            ('foreign_only',[get('EP',app,epempty,'foreign')],'unread',False),
        ]
        for tag,extra,want,defect in endpoint_cases:
            led,receipts,reg=run(app+'-endpoint-'+tag,base+extra)
            c,info=service_conditions(led,dict(root_cause=PORT,fault_object='app/'+app))
            status,ref,_=recorded_endpoints_table(led,app)
            if not a.legacy and defect:want='unverified' if 'conflict' in tag else 'not_explicitly_empty' if 'populated' in tag else 'explicit_empty'
            assert status==want==info['named_route_endpoint_capture']['state'],(tag,status,info)
            vals={k:v.value for k,v in c.conditions.items()};assert vals==dict(B='supported',M='supported',L='unknown',X='unknown')
            assert led.state['V'][PORT+'@app/'+app]==vals
            plan,_=NativeCDEA(led,NS(remaining=200),reg,None,{})._plan()
            offers=[dict(tool=x.tool,args=x.arguments) for x in plan[1]] if plan else []
            results.append(dict(app=app,group='endpoint',tag=tag,defect=defect,conditions=vals,capture_state=status,ref=ref,
                                checks=info.get('next_checks',[]),planner_offers=offers,native_receipts=receipts))
    # Node identity path: only named object binding, NOT network mechanism/link.
    node='synthetic-worker';node_raw=f'Name: {node}\nRoles: <none>\nConditions: displayed\nAddresses: displayed\nCapacity: displayed\nAllocatable: displayed\n'
    def node_desc(k,body,version=0,name=node):return (version,'DescribeResource',dict(resource_type=k,name=name),body)
    node_results=[('canonical',[node_desc('nodes',node_raw)],'supported',False),
                  ('upper',[node_desc('NODES',node_raw)],'unknown',True),
                  ('short',[node_desc('no',node_raw)],'unknown',True),
                  ('same_wire_conflict',[node_desc('nodes',node_raw),node_desc('nodes',node_raw.replace(node,'different-node'),1)],'conflict',False),
                  ('mixed_alias_conflict',[node_desc('nodes',node_raw),node_desc('NO',node_raw.replace(node,'different-node'),1)],'supported',True),
                  ('different_node',[node_desc('nodes',node_raw),node_desc('NO',node_raw.replace(node,'different-node'),name='different-node')],'supported',False)]
    for tag,spec,want,defect in node_results:
        led,rs,reg=run('node-'+tag,spec);binding,attempt=node_description_binding(led,'node/'+node)
        assert binding.verdict==want,(tag,binding)
        results.append(dict(group='node_identity_only',tag=tag,defect=defect,B=binding.verdict.value,attempted=attempt,source_conflicts=sorted(binding.source_conflicts),native_receipts=rs))
    # Quota/ServiceAccount capture context from same native real observations. No admission proof.
    q='test-quota';account='test-account'
    qi=f'NAME AGE REQUEST LIMIT\n{q} 1d requests.cpu: 2/2\n'
    qd=f'Name: {q}\nNamespace: {N}\nResource Used Hard\nrequests.cpu 2 2\n'
    aq=f'Name: {account}\nNamespace: {N}\n'
    def qget(k,raw,ns=N,version=0):return (version,'GetResources',dict(resource_type=k,namespace=ns),raw)
    def qdesc(k,name,raw,ns=N,version=0):return (version,'DescribeResource',dict(resource_type=k,name=name,namespace=ns),raw)
    quota_cases=[
        ('canonical',[qget('resourcequota',qi),qdesc('resourcequota',q,qd)],'cross_checked_displayed_inventory',False),
        ('upper_inventory',[qget('RESOURCEQUOTA',qi),qdesc('resourcequota',q,qd)],'inventory_unavailable',True),
        ('upper_detail',[qget('resourcequota',qi),qdesc('RESOURCEQUOTAS',q,qd)],'details_required',True),
        ('alias_conflict',[qget('resourcequota',qi),qget('RESOURCEQUOTA',qi.replace('2/2','1/2'),version=1),qdesc('resourcequota',q,qd)],'cross_checked_displayed_inventory',True),
        ('same_wire_conflict',[qget('resourcequota',qi),qget('resourcequota',qi.replace('2/2','1/2'),version=1),qdesc('resourcequota',q,qd)],'inventory_unverified_or_conflicting',False),
        ('foreign_conflict',[qget('resourcequota',qi),qget('RESOURCEQUOTA',qi.replace('2/2','1/2'),ns='foreign'),qdesc('resourcequota',q,qd)],'cross_checked_displayed_inventory',False)]
    def observed(led):
        return {e['step']:NS(id=e['step'],arguments=e['args'],tool=e['tool'],text=led.raw(e['step']))
                for e in led.entries if e['status']=='observed'}
    for tag,spec,want,defect in quota_cases:
        led,rs,reg=run('quota-'+tag,spec);rows=observed(led);report=captured_quota_inventory(rows,N,{1},1)
        assert report['state']==want,(tag,report)
        results.append(dict(group='quota_capture_only',tag=tag,defect=defect,state=report['state'],report=report,native_receipts=rs))
    # The production adapter extracts public frozen source members (not sealed results); use an already prepared synthetic root.
    from adapters import engine
    synth_root=folder/'synthetic-root';shutil.copytree(src/'agents/cloudops_skill_agent',synth_root/'agents/cloudops_skill_agent',ignore=shutil.ignore_patterns('__pycache__','*.pyc'))
    with engine(synth_root):
        for tag,spec,want,defect in (
            ('canonical',[qdesc('serviceaccounts',account,aq)],True,False),
            ('upper',[qdesc('SA',account,aq)],False,True),
            ('mixed',[qdesc('SeRvIcEaCcOuNtS',account,aq)],False,True),
            ('foreign',[qdesc('SA',account,aq.replace('Namespace: '+N,'Namespace: foreign'),'foreign')],False,False),
            ('other_name',[qdesc('SA','other',aq.replace('Name: '+account,'Name: other'))],False,False)):
            led,rs,reg=run('account-'+tag,spec);rep=capture_context(dict(observed=observed(led)),N,account)
            assert bool(rep['configured_account_present_refs'])==want
            results.append(dict(group='account_capture_only',tag=tag,defect=defect,report=rep,native_receipts=rs))
    report=dict(legacy=a.legacy,synthetic_cases=len(results),matrix_cases_with_preexisting_defects=sum(r['defect'] for r in results),records=results,provider_calls=0,remote_writes=0,official_scores=0)
    (folder/'summary.json').write_text(dump(report)+'\n')
    print(dump({k:v for k,v in report.items() if k!='records'}))
class NativeTypedQueryScopeTests(unittest.TestCase):
    def test_owner_endpoint_and_pending_kinds_scoped_controls(self):
        for legacy in (False,True):
            with self.subTest(legacy=legacy),tempfile.TemporaryDirectory(prefix='typed-query-') as d:
                work=Path(d)/'case'
                cmd=[sys.executable,'-B',str(Path(__file__).resolve()),'--out',str(work)]
                if legacy:cmd.append('--legacy')
                p=subprocess.run(cmd,env=dict(os.environ,PYTHONDONTWRITEBYTECODE='1'),capture_output=True,text=True,timeout=120)
                self.assertEqual(p.returncode,0,p.stderr[-4000:])
                summary=json.loads((work/'summary.json').read_text())
                self.assertEqual(summary['synthetic_cases'],83);self.assertEqual(summary['provider_calls'],0)

if __name__=='__main__':
    if '--out' in sys.argv:main()
    else:unittest.main()
