"""Scoped Service inventory adversarial fixtures using true native ToolExecutor and CDEA planner.

Conflicting same-query bytes *must* come from two deliberately different local
synthetic snapshot versions, because actual fixed Benchmark snapshots are stable.
This exercises conservative receipt-comparison semantics, not alleged live data.
No model, scores, real case data, network, or production modifications.
"""
from pathlib import Path
from types import SimpleNamespace as NS
import argparse, copy, hashlib, json, sys, os, subprocess, tempfile, unittest
D=Path(__file__).resolve().parent
SCI=D.parents[2]
def h(x):return hashlib.sha256(x.encode()).hexdigest()
def dump(x):return json.dumps(x,sort_keys=True,separators=(',',':'),ensure_ascii=False)
def key(t,a):return t+':'+json.dumps(a,separators=(',',':'))
def inv(kind='services',ns='boutique',**kwargs):return dict(resource_type=kind,namespace=ns,**kwargs)
def cachekey(a):
    from tools.snapshot import normalize_resource_type
    kind=normalize_resource_type(a['resource_type']);params=dict(resource_type=kind,name=a.get('name') or '',namespace=a['namespace'])
    for field in ('output_wide','show_labels','output_yaml','label_selector'):
        if a.get(field):params[field]=a[field]
    return key('GetResources',params)
def table(name,fmt='plain'):
    header='NAME TYPE CLUSTER-IP EXTERNAL-IP PORT(S) AGE'
    body=name+' ClusterIP 10.0.0.11 <none> 80/TCP 1m'
    if fmt=='wide':header+=' SELECTOR';body+=' app='+name
    if fmt=='labels':header+=' LABELS';body+=' app='+name
    return header+'\n'+body+'\n'
def prepare(dir,app,cache,registry_category='service'):
    from tools.cloudops import create_k8s_tools,build_tool_registry
    from runtime.core import ToolExecutor
    # Unique synthetic source root. No metadata/labels hidden.
    dir.mkdir(parents=True)
    (dir/'tool_cache.json').write_text(dump(cache))
    registry=build_tool_registry(create_k8s_tools(str(dir),system='boutique',fault_category=registry_category))
    return registry,ToolExecutor(registry)
def no_net(event,args):
    if event.startswith(('socket.','subprocess.','os.system','os.spawn','os.exec')):raise PermissionError('No external I/O')
    if event=='open' and isinstance(args[0],(str,bytes,os.PathLike)):
        path=Path(os.fsdecode(args[0])).resolve()
        if any(path.is_relative_to(x) for x in CASE_DENIALS):raise PermissionError('No real benchmark')
def main():
    assert len(sys.argv)==3 and sys.argv[1]=='--worker'
    root=SCI;out=Path(sys.argv[2]);out.mkdir()
    global CASE_DENIALS;CASE_DENIALS=(SCI/'benchmark',root/'benchmark')
    sys.dont_write_bytecode=True;sys.path.insert(0,str(root/'agents/cloudops_skill_agent'));sys.path.insert(0,str(root/'research/rca_evidence/runtime'));sys.addaudithook(no_net)
    from cdea_online_state import OnlineLedger
    from cdea_route_inventory import direct_route_refs
    from asrs_scheduling import observed_rows
    from asrs_workload import service_inventory_refs,SERVICE_CAUSES
    from native_cdea_acquisition import NativeCDEA
    records=[]
    for app in ('frontend','currencyservice'):
        other='synthetic-other';base=inv();wide=inv('SVC',output_wide=True);labels=inv('SVC',show_labels=True)
        yaml=inv('SVC',output_yaml=True)
        selector=inv('SVC',label_selector='role=other')
        sel_app=inv('SVC',label_selector='app='+app)
        named_other=inv('SVC',name=other);named_app=inv('SVC',name=app)
        foreign=inv('SVC','foreign-ns');wrong_kind=inv('serviceaccounts')
        raw=table(app);unrelated=table(other);w=table(app,'wide');l=table(app,'labels')
        yaml_raw='apiVersion: v1\nkind: Service\nmetadata:\n  name: '+app+'\n  namespace: boutique\n'
        sa='NAME SECRETS AGE\nsynthetic-other 0 1m\n'
        # Each row: name, tuple of identical/different request observations, expected route admissibility,
        # whether sources differ only to deliberately emulate inconsistent same-query returns.
        entries=[
          ('same_wire_conflict',[(base,raw),(base,unrelated)],False,True),
          ('uppercase_alias_conflict',[(base,raw),(inv('SVC'),unrelated)],False,True),
          ('lower_alias_conflict',[(inv('svc'),raw),(inv('service'),unrelated)],False,True),
          ('reverse_upper_alias_conflict',[(inv('SVC'),unrelated),(base,raw)],False,True),
          ('same_bytes_duplicate_alias',[(base,raw),(inv('SVC'),raw)],True,False),
          ('default_vs_wide',[(base,raw),(wide,w)],True,False),
          ('default_vs_labels',[(base,raw),(labels,l)],True,False),
          ('default_vs_yaml_v2',[(base,raw),(yaml,yaml_raw)],True,False),
          ('different_selector',[(base,raw),(selector,unrelated)],True,False),
          ('two_different_selectors',[(dict(base,label_selector='app='+app),raw),(selector,unrelated)],True,False),
          ('different_name',[(base,raw),(named_other,unrelated)],True,False),
          ('specified_name_vs_all',[(base,raw),(named_app,raw)],True,False),
          ('different_namespace',[(base,raw),(foreign,unrelated)],True,False),
          ('different_resource_kind',[(base,raw),(wrong_kind,sa)],True,False),
          ('foreign_only_anchor',[(base,unrelated),(foreign,raw)],False,False),
          ('different_selectors_only_other_apps',[(base,unrelated),(selector,unrelated)],False,False),
          ('upper_only',[(inv('SVC'),raw)],True,False),
        ]
        for n, observations,expected,conflicting in entries:
            case=out/(app+'-'+n)
            pod=app+'-test-q-p';rs=app+'-test-q';ns='boutique'
            desc=lambda k,n:dict(resource_type=k,name=n,namespace=ns)
            body=f'Name: {pod}\nNamespace: {ns}\nLabels: app={app}\n        pod-template-hash=abc\nControlled By: ReplicaSet/{rs}\nStatus: Running\nIP: 10.0.0.7\nContainers:\n  main:\n    Port: 8080/TCP\n    State: Running\n    Ready: True\n    Readiness: grpc <pod>:8080  delay=5s\nConditions:\n  Ready True\n  ContainersReady True\n'
            owner=[(desc('pods',pod),body),(desc('replicasets',rs),f'Name: {rs}\nNamespace: {ns}\nControlled By: Deployment/{app}\n'),
                   (desc('deployments',app),f'Name: {app}\nNamespace: {ns}\nNewReplicaSet: {rs} (1/1 replicas created)\n')]
            cache={key('DescribeResource',a):b for a,b in owner}
            # Each query observation produced by the original native tool from a concrete synthetic
            # cache. Nonconflicting rows share one stable cache; conflicting rows intentionally
            # use two versions, which the ledger must treat as inconsistent, not actual Benchmark behavior.
            normal=dict(cache)
            if not conflicting:
                for a,b in observations:
                    k=cachekey(a)
                    if k in normal:assert normal[k]==b
                    normal[k]=b
            category='codedefect' if any(a.get('output_yaml') for a,b in observations) else 'service'
            reg,ex=prepare(case/'snapshot',app,normal,category)
            led=OnlineLedger(ns)
            raw_values=[]
            def append(tool,args,expect,exec_=ex):
                args=copy.deepcopy(args);got=exec_.execute(tool,args)
                assert got['error'] is None and got['observation']==expect,(n,args,got)
                ref=len(led.entries)+1;before=copy.deepcopy(args)
                led.append(NS(step_id=ref,action_name=tool,action_input=args,observation=got['observation'],error=got['error']))
                assert led.entries[-1]['args']==args==before and led.raw(ref)==expect
                raw_values.append(dict(ref=ref,tool=tool,arguments=before,sha256=h(expect),status=led.entries[-1]['status']))
            for a,b in owner:append('DescribeResource',a,b)
            for i,(a,b) in enumerate(observations):
                if conflicting:
                    _,one=prepare(case/f'conflict-version{i}',app,cache|{cachekey(a):b},category)
                else:one=ex
                append('GetResources',a,b,one)
            engine=NativeCDEA(led,NS(remaining=200),reg,None,{})
            plan,_=engine._plan()
            reads=[dict(tool=c.tool,arguments=c.arguments) for c in plan[1] if c.tool=='DescribeResource'
                and c.arguments==dict(resource_type='services',name=app,namespace=ns)] if plan else []
            route=[c.identity for c,info in led.evaluated if c.identity.split('@')[0] in SERVICE_CAUSES]
            direct=direct_route_refs(led,app,observed_rows(led));observed=bool(reads)
            assert bool(route)==observed==bool(direct),(n,route,reads,direct)
            # No Service detail has yet been retrieved: mere list receipt must not grant support.
            assert all(all(v=='unknown' for v in c.conditions.values()) for c,info in led.evaluated if c.identity in route)
            record=dict(app=app,test=n,expected_corrected=expected,actual_planner_admitted=observed,
              direct_refs=direct,inventory_refs=service_inventory_refs(led,app),read=reads,route_count=len(route),
              distinct_snapshot_versions=conflicting,retained_wire_and_exact_body=raw_values,source_variant="corrected")
            records.append(record)
            assert observed==expected,n
    (out/'summary.json').write_text(dump(records)+'\n')
    print(dump(dict(checked=len(records),source_variant="corrected",known_semantic_failure_count=sum(r['actual_planner_admitted']!=r['expected_corrected'] for r in records),other_controls_match=sum(r['actual_planner_admitted']==r['expected_corrected'] for r in records),real_models=0,official_scores=0,records=[(x['app'],x['test'],x['actual_planner_admitted']) for x in records])))
class ServiceAliasQueryPrefix(unittest.TestCase):
    def test_all_scoped_query_views_and_conflicting_receipts(self):
        with tempfile.TemporaryDirectory(prefix='synthetic-service-query-') as d:
            proc=subprocess.run([sys.executable,'-B',str(Path(__file__).resolve()),'--worker',str(Path(d)/'case')],
                stdout=subprocess.PIPE,stderr=subprocess.PIPE,text=True,timeout=90)
            if proc.returncode:self.fail(proc.stderr[-4000:])
            result=json.loads(proc.stdout.splitlines()[-1])
            self.assertEqual(result['checked'],34)
            self.assertEqual(result['known_semantic_failure_count'],0)
            self.assertEqual(result['other_controls_match'],34)
            self.assertEqual(result['real_models'],0)
            self.assertEqual(result['official_scores'],0)
if __name__=='__main__':
    if len(sys.argv)>1 and sys.argv[1]=='--worker':main()
    else:unittest.main()
