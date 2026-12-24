"""Enumerate actual registered native kind spellings and role-independent identity gates.

Generic payloads test transport/identity ONLY, not mechanism semantics. Detailed
workload/endpoint/credential comparisons are separate tests. No real cases or SDK.
"""
from pathlib import Path
from types import SimpleNamespace as NS
import argparse,hashlib,json,os,sys,subprocess,tempfile,unittest
D=Path(__file__).resolve().parent
ROOT=D.parents[2]
def dump(x):return json.dumps(x,sort_keys=True,separators=(',',':'),ensure_ascii=False)
def H(x):return hashlib.sha256(x.encode()).hexdigest()
def key(t,args):return t+':'+json.dumps(args,separators=(',',':'))
def vary(a):return sorted({a,a.upper(),''.join(ch.upper() if i%2==0 else ch for i,ch in enumerate(a))})
def main():
    p=argparse.ArgumentParser();p.add_argument('--legacy',action='store_true');p.add_argument('--out',required=True)
    a=p.parse_args();src=ROOT;folder=Path(a.out);folder.mkdir()
    sys.dont_write_bytecode=True;sys.path.insert(0,str(src/'agents/cloudops_skill_agent'));sys.path.insert(0,str(src/'research/rca_evidence/runtime'))
    def safe(event,args):
        if event.startswith(('socket.','subprocess.','os.system','os.spawn','os.exec')):raise PermissionError('no external operations')
        if event=='open' and isinstance(args[0],(str,bytes,os.PathLike)):
            q=Path(os.fsdecode(args[0])).resolve()
            if q.is_relative_to(src/'benchmark'):raise PermissionError('no real case data')
    sys.addaudithook(safe)
    from tools.snapshot import RESOURCE_ALIASES_DB,CLUSTER_SCOPED_RESOURCE_TYPES,YAML_SNAPSHOT_RESOURCES
    from tools.cloudops import create_k8s_tools,build_tool_registry
    from runtime.core import ToolExecutor
    from evidence_ledger import EvidenceLedger
    from cdea_query_identity import SemanticQueryContract,VERSION
    from native_cdea_acquisition import cdea_evidence_version,new_native_receipt,observed_identity
    from cdea_actions import select_check,validated_arguments
    from observation_helpers import action_key
    kindmap={}
    for alias,kind in RESOURCE_ALIASES_DB.items():kindmap.setdefault(kind,set()).update(vary(alias))
    cache={};N='boutique'
    def get_args(kind,namespace=None,**kw):
        args=dict(resource_type=kind,**kw)
        if kind not in CLUSTER_SCOPED_RESOURCE_TYPES:args['namespace']=namespace or N
        return args
    def cache_args(tool,kind,wire):
        a=dict(resource_type=kind,name=wire.get('name',''))
        if kind not in CLUSTER_SCOPED_RESOURCE_TYPES:a['namespace']=wire.get('namespace',N)
        if tool=='GetResources':
            for f in ('output_wide','show_labels','label_selector','output_yaml'):
                if wire.get(f):a[f]=wire[f]
        return a
    observed_data={}
    descriptors=[]
    for kind in sorted(kindmap):
        name='synthetic-'+kind
        listtext=f'NAME AGE\n{name} 1m\n'
        desc=f'Name: {name}\n'+('' if kind in CLUSTER_SCOPED_RESOURCE_TYPES else 'Namespace: boutique\n')+'Fixture: metadata-only\n'
        for path,tool,wire,text in (
            ('v1','GetResources',get_args(kind),listtext),
            ('v2','GetResources',get_args(kind),listtext),
            ('describe','DescribeResource',get_args(kind,name=name),desc),
            *( [('v2-yaml','GetResources',get_args(kind,output_yaml=True),f'kind: List\nitems: []\n# synthetic {kind}\n')] if kind in YAML_SNAPSHOT_RESOURCES else [])
        ):
            cache[key(tool,cache_args(tool,kind,wire))]=text
            descriptors.append((kind,path,tool,wire,text))
        # For same-kind different view/name/scope tests, return legitimate independent cached values.
        cache[key('GetResources',cache_args('GetResources',kind,get_args(kind,output_wide=True)))]=listtext
        if kind not in CLUSTER_SCOPED_RESOURCE_TYPES:
            cache[key('GetResources',cache_args('GetResources',kind,get_args(kind,namespace='foreign-ns')))]=listtext
        cache[key('GetResources',cache_args('GetResources',kind,get_args(kind,name=name)))]=listtext
    ep_normal=dict(resource_type='endpoints',name='synthetic-ep-named',namespace=N)
    ep_raw='NAME ENDPOINTS AGE\nsynthetic-ep-named <none> 8m\n'
    cache[key('GetResources',cache_args('GetResources','endpoints',ep_normal))]=ep_raw
    descriptors.extend(('endpoints',path,'GetResources',ep_normal,ep_raw) for path in ('v1-ep-named','v2-ep-named'))
    case=folder/'synthetic';case.mkdir();(case/'tool_cache.json').write_text(dump(cache))
    regs={k:build_tool_registry(create_k8s_tools(str(case),system='boutique',fault_category=f))
          for k,f in [('v1','service'),('v2','codedefect')]}
    ex={k:ToolExecutor(reg) for k,reg in regs.items()}
    contracts={k:SemanticQueryContract(reg,N,incident='fixture-mechanism-only',capture='synthetic-fixed-snapshot',version=VERSION) for k,reg in regs.items()}
    def book(mode):return EvidenceLedger(N) if a.legacy else EvidenceLedger(N,query_contract=contracts[mode])
    def identity(e,mode):return observed_identity(e,regs[mode],N) if a.legacy else contracts[mode].receipt(e)
    if not a.legacy:
        q=dict(resource_type='services',namespace=N)
        assert contracts['v1'].query('GetResources',q)!=contracts['v2'].query('GetResources',q),'schema variants wrongly merged'
    def exec_one(tool,args,mode):
        r=ex[mode].execute(tool,args)
        assert r['error'] is None,(tool,args,r)
        return r['observation']
    def put(l,t,args,raw):
        snapshot=dump(args)
        ref=len(l.entries)+1;l.append(NS(step_id=ref,action_name=t,action_input=args,observation=raw,error=None))
        assert dump(l.entries[-1]['args'])==snapshot and l.raw(ref)==raw
        return l.entries[-1]
    results=[];unsupported=[]
    for kind,path,tool,wire,text in descriptors:
        mode='v2' if path.startswith('v2') else 'v1';reg=regs[mode]
        canon=exec_one(tool,wire,mode)
        if tool=='DescribeResource' and kind=='namespaces':
            assert 'not supported' in canon
            for sp in sorted(kindmap[kind]):
                req=wire|{'resource_type':sp};raw=exec_one(tool,req,mode);assert raw==canon
                l=book(mode);e=put(l,tool,req,raw);assert e['status']=='error' and identity(e,mode) is None
                if not a.legacy:assert contracts[mode].query(tool,req) is None
                unsupported.append(dict(kind=kind,path=path,spelling=sp,status=e['status']))
            continue
        assert canon==text,(kind,path,canon,text)
        for sp in sorted(kindmap[kind]):
            req=wire|{'resource_type':sp};raw=exec_one(tool,req,mode);assert raw==canon
            l=book(mode);e=put(l,tool,req,raw);assert e['status']=='observed'
            assert contracts[mode].query(tool,req)==contracts[mode].query(tool,wire) and contracts[mode].kind(tool,req)==kind
            active_expected=(kind=='secrets' and path in ('v1','v2')) or (kind=='endpoints' and path in ('v1-ep-named','v2-ep-named'))
            assert (contracts[mode].active_query(tool,req) is not None)==active_expected
            if active_expected:assert contracts[mode].active_query(tool,req)==contracts[mode].active_query(tool,wire)
            prior=cdea_evidence_version(l,reg);assert len(prior)==1
            check=dict(tool=tool,arguments=wire,basis=1,supports='A same scope captured receipt provides this local comparison input.',challenges='A distinct or unavailable captured receipt cannot establish the input.')
            _,admitted=select_check([check],l,reg)
            put(l,tool,wire,canon)
            fresh=new_native_receipt(l,reg)
            unchanged=cdea_evidence_version(l,reg)==prior
            assert fresh == (not unchanged)
            if active_expected and not a.legacy:
                assert unchanged and not admitted,(path,kind,sp,admitted)
            else:
                old=EvidenceLedger(N);put(old,tool,req,raw);old_prior=cdea_evidence_version(old,reg);_,old_admitted=select_check([check],old,reg);put(old,tool,wire,canon)
                assert fresh==new_native_receipt(old,reg) and unchanged==(cdea_evidence_version(old,reg)==old_prior) and bool(admitted)==bool(old_admitted),(path,kind,sp,fresh,admitted)
            # Must not count an already observed same semantic/action payload as a fresh test;
            # table is generic, so admitted hypothetical check only probes the gate, not actual demand.
            results.append(dict(kind=kind,path=path,spelling=sp,canonical=kind,native_equal=True,native_hash=H(raw),
              wire_retained=True,active_whitelist=active_expected,research_identity_same=unchanged,false_fresh=fresh,equivalent_read_gate_admitted=bool(admitted),
              validated_kind=validated_arguments(tool,req,reg,N).get('resource_type')))
    positive_controls=[];reg=regs['v1']
    for kind in sorted(kindmap):
        wire=get_args(kind);raw=exec_one('GetResources',wire,'v1')
        for label,other in [('different_view',wire|dict(output_wide=True)),('different_name',wire|dict(name='synthetic-'+kind))]+(
                         [('foreign_namespace',wire|dict(namespace='foreign-ns'))] if kind not in CLUSTER_SCOPED_RESOURCE_TYPES else []):
            raw_other=exec_one('GetResources',other,'v1');assert raw==raw_other
            l=book('v1');put(l,'GetResources',wire,raw);base=cdea_evidence_version(l,reg);e=put(l,'GetResources',other,raw_other)
            distinct=new_native_receipt(l,reg)
            if label=='foreign_namespace':assert identity(e,'v1') is None and not distinct
            else:assert distinct and cdea_evidence_version(l,reg)!=base
            positive_controls.append(dict(kind=kind,control=label,scope_distinct=distinct,foreign_admitted=identity(e,'v1') is not None))
        # A changed valid return of same query must retain a new observation identity. This is
        # deliberate two-capture fixture, not actual fixed snapshot behavior.
        l=book('v1');put(l,'GetResources',wire,raw);put(l,'GetResources',wire,raw+'other-row 1m\n')
        assert new_native_receipt(l,reg);positive_controls.append(dict(kind=kind,control='changed_return',scope_distinct=True))
    for invalid in (' pod','pod ','sVcsx','EP ',' secreTS'):
        req=dict(resource_type=invalid,namespace=N)
        raw=exec_one('GetResources',req,'v1');l=book('v1');e=put(l,'GetResources',req,raw)
        assert e['status']=='error' and identity(e,'v1') is None
        positive_controls.append(dict(control='invalid_spelling',spelling=invalid,status=e['status']))
    summary=dict(legacy=a.legacy,kind_count=len(kindmap),registered_kind_path_spellings=len(results),
       no_validated_namespace_describe=len(unsupported),false_fresh=sum(x['false_fresh'] for x in results),
       equivalent_read_gate_admitted=sum(x['equivalent_read_gate_admitted'] for x in results),controls=len(positive_controls),
       by_kind={k:dict(comparisons=sum(x['kind']==k for x in results),false_fresh=sum(x['kind']==k and x['false_fresh'] for x in results),
                       repeated_gate=sum(x['kind']==k and x['equivalent_read_gate_admitted'] for x in results)) for k in sorted(kindmap)},
       details=results,unsupported=unsupported,control_rows=positive_controls,provider_calls=0,scored=False,remote_writes=0)
    assert len(results)==582 and len(positive_controls)==81
    generic=[x for x in results if 'ep-named' not in x['path']];ep_named=[x for x in results if 'ep-named' in x['path']]
    assert len(generic)==564 and len(ep_named)==18
    assert sum(x['false_fresh'] for x in generic)==(458 if a.legacy else 448) and sum(x['equivalent_read_gate_admitted'] for x in generic)==(458 if a.legacy else 448)
    assert sum(x['false_fresh'] for x in ep_named)==(16 if a.legacy else 0) and sum(x['equivalent_read_gate_admitted'] for x in ep_named)==(16 if a.legacy else 0)
    summary.update(generic_564_false_fresh=sum(x['false_fresh'] for x in generic),named_ep_18_false_fresh=sum(x['false_fresh'] for x in ep_named))
    # Ordinary list/named table only; legal other queries retain audit Q but no active comparison.
    for mode,contract in contracts.items():
        for x in [dict(resource_type='secrets',namespace=N,name='individual'),dict(resource_type='secrets',namespace=N,output_wide=True),dict(resource_type='endpoints',namespace=N),dict(resource_type='endpoints',namespace=N,name='synthetic-ep-named',show_labels=True)]:
            assert contract.query('GetResources',x) is not None and contract.active_query('GetResources',x) is None
        if mode=='v1':
            x=dict(resource_type='secrets',namespace=N, label_selector='');assert contract.active_query('GetResources',x) is None
        else:
            x=dict(resource_type='secrets',namespace=N,output_yaml=True);assert contract.query('GetResources',x) is not None and contract.active_query('GetResources',x) is None
    # Real registered schema defaults: preserve known omitted/None/False
    # equivalence, reject tolerated malformed fields, and do not infer new
    # empty-string, selector or cluster-scope equivalences.
    defaults=[]
    for mode,c in contracts.items():
        for kind in ("services","pods","nodes"):
            cluster=kind=="nodes";name="synthetic-"+kind
            base=get_args(kind)
            for tool,wire in (("GetResources",base),("DescribeResource",base|dict(name=name))):
                original=ex[mode].execute(tool,wire);baseq=c.query(tool,wire)
                assert baseq is not None
                controls=[]
                if tool=="GetResources":
                    controls += [("none-name",{"name":None},"equal"),("empty-name",{"name":""},"different"),
                                 ("false-labels",{"show_labels":False},"equal"),("false-wide",{"output_wide":False},"equal"),
                                 ("unknown",{"unknown_field":False},"reject"),("integer-bool",{"output_wide":0},"reject")]
                    if mode=="v1":controls += [("none-selector",{"label_selector":None},"equal"),
                                                ("empty-selector",{"label_selector":""},"different")]
                    else:controls += [("false-yaml",{"output_yaml":False},"equal")]
                if cluster:
                    controls += [("none-ns",{"namespace":None},"equal"),
                        ("current-ns",{"namespace":N},"equal" if tool=="DescribeResource" else "different"),
                        ("foreign",{"namespace":"foreign"},"reject")]
                else:
                    controls += [("none-ns",{"namespace":None},"native-error-reject"),
                                 ("empty-ns",{"namespace":""},"native-error-reject"),
                                 ("foreign",{"namespace":"foreign"},"reject")]
                for label,changes,want in controls:
                    actual=wire|changes;native=ex[mode].execute(tool,actual);q=c.query(tool,actual)
                    if want in ("equal","different"):
                        assert native["error"] is None and native["observation"]==original["observation"],(mode,kind,tool,label,native)
                        assert q is not None and (q==baseq)==(want=="equal")
                    else:
                        assert q is None
                        if want=="native-error-reject":assert native!=original
                    defaults.append(dict(mode=mode,kind=kind,tool=tool,label=label,expected=want))
    assert len(defaults)==81
    summary["schema_default_controls"]=len(defaults)
    # The native V2 YAML method has a different support set from V1 selector.
    for kind in kindmap:
        wire=get_args(kind,output_yaml=True)
        if kind not in YAML_SNAPSHOT_RESOURCES:
            error=ex["v2"].execute("GetResources",wire)
            assert error["error"] or str(error["observation"]).startswith("Error")
            assert contracts["v2"].query("GetResources",wire) is None
    c=contracts["v1"];q=base_secret=dict(resource_type="secrets",namespace=N)
    assert c.query("GetResources",q)!=SemanticQueryContract(regs["v1"],N,incident="other",capture=c.capture).query("GetResources",q)
    assert c.query("GetResources",q)!=SemanticQueryContract(regs["v1"],N,incident=c.incident,capture="other").query("GetResources",q)
    (folder/'summary.json').write_text(dump(summary)+'\n')
    print(dump({k:v for k,v in summary.items() if k not in ('details','unsupported','control_rows')}))
class RegisteredQueryContract(unittest.TestCase):
    def test_real_native_aliases_queries_and_legacy_recovery(self):
        for legacy in (False,True):
            with self.subTest(legacy=legacy),tempfile.TemporaryDirectory(prefix='query-contract-') as d:
                cmd=[sys.executable,'-B',str(Path(__file__).resolve()),'--out',str(Path(d)/'work')]
                if legacy:cmd.append('--legacy')
                p=subprocess.run(cmd,env=dict(os.environ,PYTHONDONTWRITEBYTECODE='1'),
                                 capture_output=True,text=True,timeout=120)
                self.assertEqual(p.returncode,0,p.stderr[-3500:])
                report=json.loads((Path(d)/'work'/'summary.json').read_text())
                self.assertEqual(report['registered_kind_path_spellings'],582)
                self.assertEqual(report['controls'],81)
                self.assertEqual(report['schema_default_controls'],81)
                self.assertEqual(report['generic_564_false_fresh'],458 if legacy else 448)
                self.assertEqual(report['named_ep_18_false_fresh'],16 if legacy else 0)
                self.assertEqual(report['provider_calls'],0)

if __name__=='__main__':
    if '--out' in sys.argv:main()
    else:unittest.main()

