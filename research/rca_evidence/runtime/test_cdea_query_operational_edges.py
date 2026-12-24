"""Independent active-Q negative controls on actual native snapshot tools."""
from pathlib import Path
from types import SimpleNamespace as NS
import argparse,hashlib,json,sys,os,subprocess,tempfile,unittest
D=Path(__file__).resolve().parent
N='boutique';ROOT=D.parents[2]
def key(t,a):return t+':'+json.dumps(a,separators=(',',':'))
def dump(x):return json.dumps(x,sort_keys=True,separators=(',',':'))
def main():
    p=argparse.ArgumentParser();p.add_argument('--out',required=True);a=p.parse_args();root=ROOT;folder=Path(a.out);folder.mkdir()
    sys.dont_write_bytecode=True;sys.path.insert(0,str(root/'agents/cloudops_skill_agent'));sys.path.insert(0,str(root/'research/rca_evidence/runtime'))
    def deny(event,args):
        if event.startswith(('socket.','subprocess.','os.system','os.spawn','os.exec')):raise PermissionError('no external operations')
        if event=='open' and isinstance(args[0],(str,bytes,os.PathLike)):
            q=Path(os.fsdecode(args[0])).resolve()
            if q.is_relative_to(root/'benchmark'):raise PermissionError('no real cases')
    sys.addaudithook(deny)
    from tools.cloudops import create_k8s_tools,build_tool_registry
    from runtime.core import ToolExecutor
    from cdea_query_identity import SemanticQueryContract,VERSION
    from cdea_online_state import OnlineLedger
    from native_cdea_acquisition import cdea_evidence_version,new_native_receipt
    from cdea_actions import select_check
    from advisor_plan import admit_read_batch,declared_capabilities
    from native_semantic_acquisition import semantic_input_choices
    from asrs_node_scope import node_description_binding
    from asrs_workload import recorded_endpoints_table
    def make(name,cache,cat='service'):
        f=folder/name;f.mkdir();(f/'tool_cache.json').write_text(dump(cache));reg=build_tool_registry(create_k8s_tools(str(f),system='boutique',fault_category=cat))
        return reg,ToolExecutor(reg)
    def ledger(reg,name):
        contract=SemanticQueryContract(reg,N,incident=name,capture='synthetic-fixed-snapshot',version=VERSION)
        return OnlineLedger(N,query_contract=contract),contract
    def put(l,ex,t,args):
        got=ex.execute(t,args);ref=len(l.entries)+1;e=NS(step_id=ref,action_name=t,action_input=args,observation=got['observation'],error=got['error'])
        l.append(e);assert l.raw(ref)==got['observation'] and l.entries[-1]['args']==args
        return l.entries[-1]
    def offer(t,args,basis):
        return dict(tool=t,arguments=args,basis=basis,supports='A scoped return supplies a complementary observed input.',challenges='An unavailable return cannot establish this scoped input.')
    rows=[]
    ep='synthetic-route';sname='test-ref'
    base_secret=dict(resource_type='secrets',namespace=N);upper_secret=dict(resource_type='SECRET',namespace=N)
    base_ep=dict(resource_type='endpoints',name=ep,namespace=N);upper_ep=dict(resource_type='EP',name=ep,namespace=N)
    ep0='NAME ENDPOINTS AGE\n'+ep+' <none> 1m\n';ep1='NAME ENDPOINTS AGE\n'+ep+' 10.0.0.1:8080 1m\n'
    sec='NAME TYPE DATA AGE\n'+sname+' Opaque 1 1m\n'
    alert_key=key('GetAlerts',{});alert='No active metric anomalies detected at this time.'
    # Same qualified attempt error/unknown must not become R; still reject equivalent auto reattempt.
    for kind,canon,upper,k,body in (
        ('secret',base_secret,upper_secret,key('GetResources',dict(resource_type='secrets',name='',namespace=N)),sec),
        ('endpoint',base_ep,upper_ep,key('GetResources',dict(resource_type='endpoints',name=ep,namespace=N)),ep0)):
        for outcome in ('unknown','error'):
            cache={alert_key:alert}
            if outcome=='error':cache[k]='Error: synthetic unavailable snapshot.'
            reg,ex=make(kind+'-'+outcome,cache);l,q=ledger(reg,kind+'-'+outcome)
            put(l,ex,'GetAlerts',{});v=cdea_evidence_version(l,reg)
            e=put(l,ex,'GetResources',upper)
            assert e['status']==outcome and q.active_query('GetResources',upper)==q.active_query('GetResources',canon) and q.active_query('GetResources',upper) is not None
            assert q.active_receipt(e) is None and q.receipt(e) is None and not new_native_receipt(l,reg) and cdea_evidence_version(l,reg)==v
            _,ok=select_check([offer('GetResources',canon,1)],l,reg);assert not ok
            from native_cdea_acquisition import NativeCDEA
            record={}
            class NoDispatch:
                def __getattr__(self,name):
                    raise AssertionError("Equivalent attempted query must not reach executor: "+name)
            assert NativeCDEA(l,NoDispatch(),reg,None,{})._dispatch(record,200,
                dict(tool="GetResources",arguments=canon)) is None
            assert record==dict(status="selected_action_not_currently_admissible",read=None)

            assert l.actions[-1]['effect']['outcome']=='unavailable' and not l.actions[-1]['effect']['attributed']
            # Native Agent may later obtain a valid new observation; do not turn earlier attempt into evidence.
            _,ex2=make(kind+'-'+outcome+'-later',{k:body});fresh=put(l,ex2,'GetResources',canon)
            assert fresh['status']=='observed' and q.active_receipt(fresh) is not None and new_native_receipt(l,reg) and cdea_evidence_version(l,reg)!=v
            rows.append(dict(test=kind+'-'+outcome+'-attempt-without-R',pass_=True,refs=[x['step'] for x in l.entries],wire=[x['args'] for x in l.entries]))
    # Real same-query same bytes, then changed bytes across explicitly different synthetic source versions.
    reg,ex=make('ep-v0',{key('GetResources',dict(resource_type='endpoints',name=ep,namespace=N)):ep0});l,q=ledger(reg,'conflict')
    x=put(l,ex,'GetResources',upper_ep);v=cdea_evidence_version(l,reg);y=put(l,ex,'GetResources',base_ep)
    assert q.active_receipt(x)==q.active_receipt(y) and not new_native_receipt(l,reg) and cdea_evidence_version(l,reg)==v
    assert l.actions[-1]['effect']['outcome']=='repeat' and not l.actions[-1]['effect']['attributed']
    assert len(l.entries)==2 and [e['step'] for e in l.entries]==[1,2] and recorded_endpoints_table(l,ep)[0]=='explicit_empty'
    rows.append(dict(test='active-same-Q-hash-repeat-preserve-refs',refs=[1,2],pass_=True))
    _,ex2=make('ep-v1',{key('GetResources',dict(resource_type='endpoints',name=ep,namespace=N)):ep1})
    z=put(l,ex2,'GetResources',base_ep)
    assert q.active_query('GetResources',upper_ep)==q.active_query('GetResources',base_ep) and q.active_receipt(z)!=q.active_receipt(y) and new_native_receipt(l,reg)
    assert [x['refs'] for x in q.audit(l.entries)['active_witnesses']]==[[1,2],[3]]
    assert recorded_endpoints_table(l,ep)[0]=='unverified' and len(l.entries)==3 and [e['step'] for e in l.entries]==[1,2,3] and l.raw(1)==l.raw(2)==ep0 and l.raw(3)==ep1
    rows.append(dict(test='active-same-Q-different-raw-conflict-preserve-refs',refs=[1,2,3],pass_=True,capture='unverified'))
    # Equal literal content under different named endpoint queries is not one
    # shared Q, even if deliberately constructed snapshot bytes are identical.
    other=base_ep|dict(name="other-synthetic")
    reg,ex=make("literal-scope",{key("GetResources",dict(resource_type="endpoints",name=ep,namespace=N)):ep0,
        key("GetResources",dict(resource_type="endpoints",name=other["name"],namespace=N)):ep0})
    l,q=ledger(reg,"literal-scope")
    a=put(l,ex,"GetResources",upper_ep);b=put(l,ex,"GetResources",base_ep);c=put(l,ex,"GetResources",other)
    assert q.active_receipt(a)==q.active_receipt(b) and q.active_receipt(c)!=q.active_receipt(b)
    assert recorded_endpoints_table(l,other["name"])[0]=="unverified"
    from semantic_fact_state import TentativeState
    from semantic_fact_proposals import admit
    from candidate_claim_comparison import claim_comparisons
    def proposal(e,mechanism):
        p=dict(object="fixture",mechanism=mechanism,condition="M",direction="supports",
               interpretation="Synthetic literal comparison only",citations=[dict(ref=e["step"],quote="NAME ENDPOINTS AGE")])
        value,error=admit(p,{e["step"]:(e,l.raw(e["step"]))});assert error is None
        return value
    t=TentativeState();t.update([proposal(a,"one"),proposal(b,"one"),proposal(c,"two")])
    v=t.project(l.entries,query_contract=q)
    assert sorted(sorted(x["refs"]) for x in v["F_citations"])==[[1,2],[3]]
    for h in v["H_proposed"].values():
        h.update(canonical_status="mapped",canonical_identity=h["mechanism"]+"@app/fixture")
    assert not claim_comparisons(v,{},query_contract=q)
    _,ex2=make("literal-conflict",{key("GetResources",dict(resource_type="endpoints",name=ep,namespace=N)):ep1})
    put(l,ex2,"GetResources",base_ep)
    v=t.project(l.entries,query_contract=q)
    assert v["active_proposals"]==1 and len(v["quarantined"])==2
    assert v["F_citations"][0]["refs"]==[3]
    rows.append(dict(test="literal-active-query-scope-and-conflict",pass_=True))

    # Pending Node uppercase -> canonical recovery still lawful, never merge away the only typed-known path.
    node='synthetic-node';node_raw=f'Name: {node}\nRoles: <none>\nConditions: fixture\nAddresses: fixture\nCapacity: fixture\nAllocatable: fixture\n'
    reg,ex=make('pending-node',{key('DescribeResource',dict(resource_type='nodes',name=node)):node_raw})
    l,q=ledger(reg,'pending-node')
    a0=dict(resource_type='NO',name=node);a1=dict(resource_type='nodes',name=node)
    e=put(l,ex,'DescribeResource',a0)
    assert q.query('DescribeResource',a0)==q.query('DescribeResource',a1) and q.active_query('DescribeResource',a0) is None and node_description_binding(l,'node/'+node)[0].verdict=='unknown'
    _,ok=select_check([offer('DescribeResource',a1,1)],l,reg);assert ok
    put(l,ex,'DescribeResource',a1);assert node_description_binding(l,'node/'+node)[0].verdict=='supported'
    rows.append(dict(test='pending-node-canonical-recovery-not-suppressed',refs=[1,2],pass_=True))
    # Cluster node native Describe discards a namespace. Only the two
    # historically recognized lower-case kinds with explicit empty ns retain
    # their old typed-read fallback; Q and CDEA auto identity remain absent.
    for kind in ("node","nodes"):
        reg,ex=make("pending-empty-ns-"+kind,{key("DescribeResource",dict(resource_type="nodes",name=node)):node_raw})
        l,q=ledger(reg,"pending-empty-ns-"+kind)
        request=dict(resource_type=kind,name=node,namespace="")
        e=put(l,ex,"DescribeResource",request)
        assert e["status"]=="observed" and l.raw(e["step"])==node_raw
        assert q.query("DescribeResource",request) is None and not cdea_evidence_version(l,reg)
        assert q.audit(l.entries)["rows"][-1]["operational_semantics"]=="legacy_node_empty_namespace_typed_only"
        assert node_description_binding(l,"node/"+node)[0].verdict=="supported"
        old=OnlineLedger(N);put(old,ex,"DescribeResource",request)
        assert old.state["V"]==l.state["V"] and old.actions[-1]["effect"]==l.actions[-1]["effect"]
    for invalid in (dict(resource_type="nodes",name=node,namespace="foreign"),
                    dict(resource_type="nodes",name=node,namespace="",extra=False)):
        reg,ex=make("pending-invalid-ns-"+str(len(rows)),{key("DescribeResource",dict(resource_type="nodes",name=node)):node_raw})
        l,q=ledger(reg,"pending-invalid-ns");e=put(l,ex,"DescribeResource",invalid)
        assert q.query("DescribeResource",invalid) is None
        finding,attempted=node_description_binding(l,"node/"+node)
        assert finding.verdict=="unknown" and not attempted
        assert q.audit(l.entries)["rows"][-1]["operational_semantics"]=="unqualified"
        rows.append(dict(test="pending-invalid-ns-or-field-no-typed",pass_=True))
    rows.append(dict(test="pending-legal-empty-ns-typed-compatibility",pass_=True))

    # Q-equivalent alternative with invalid basis may not borrow admission/capability from valid anchor.
    reg,ex=make('group-anchor',{alert_key:alert});l,q=ledger(reg,'invalid-group');put(l,ex,'GetAlerts',{})
    good=offer('GetResources',base_secret,1);invalid=offer('GetResources',upper_secret,999)
    invalid['cdea_read_capability']=dict(kind='direct_discriminator',axes=['M'],predicate='synthetic_never_verified')
    current,reject=admit_read_batch([good,invalid],l,reg)
    assert reject and len(current)==1 and list(current.values())[0][1]=={1}
    assert not declared_capabilities([good,invalid],current,l,reg)
    assert semantic_input_choices([],l,reg,None,scoped_source_offers=[[good,invalid]]) is None
    rows.append(dict(test='invalid-equivalent-basis-no-borrow-no-completed-group',pass_=True))
    # Valid aliases cannot launder the same wire with a missing basis into an AND group.
    from advisor_plan import candidate_choices
    from asrs_decision import Candidate,Finding
    alias=offer('GetResources',upper_secret,1)
    missing=offer('GetResources',upper_secret,999)
    missing["cdea_read_capability"]=dict(kind="direct_discriminator",axes=["M"],predicate="synthetic_unverified")
    current,reject=admit_read_batch([alias,missing,good],l,reg)
    assert reject and len(current)==1 and next(iter(current.values()))[1]=={1}
    assert not declared_capabilities([alias,missing,good],current,l,reg)
    c1=Candidate("fixture_first@app/synthetic","snapshot",Finding(),Finding(),Finding(),Finding())
    c2=Candidate("fixture_second@app/synthetic","snapshot",Finding(),Finding(),Finding(),Finding())
    def detail(batch,together=True):
        return dict(next_checks=batch,all_next_checks_required=together,next_check_obligations=["M"])
    assert candidate_choices([(c1,detail([alias,missing,good]))],l,reg,None) is None
    assert candidate_choices([(c1,detail([alias,good]))],l,reg,None) is None
    plan=candidate_choices([(c1,detail([alias])),(c2,detail([missing,good]))],l,reg,None)
    assert len(plan[1])==1 and len(plan[1][0].candidate_groups)==1
    assert next(iter(plan[1][0].candidate_groups))[2]==c1.identity
    shared=candidate_choices([(c1,detail([alias])),(c2,detail([good]))],l,reg,None)
    assert len(shared[1])==1 and {x[2] for x in shared[1][0].candidate_groups}=={c1.identity,c2.identity}
    assert shared[1][0].arguments["resource_type"]=="SECRET"
    rows.append(dict(test="same_wire_bad_anchor_and_independent_groups",pass_=True))
    # A provider may tolerate extra fields. Never make that response a qualified
    # typed observation or a new automatic anchor; preserve native W unchanged.
    reg,ex=make("strict-input",{alert_key:alert,key('GetResources',dict(resource_type='secrets',name='',namespace=N)):sec})
    l,q=ledger(reg,"strict-input");put(l,ex,"GetAlerts",{});v=cdea_evidence_version(l,reg)
    for bad in (upper_secret|{"unknown_schema_field":True},upper_secret|{"output_wide":0}):
        e=put(l,ex,"GetResources",bad)
        assert q.query("GetResources",bad) is None and q.receipt(e) is None
        assert cdea_evidence_version(l,reg)==v and not new_native_receipt(l,reg)
        assert l.actions[-1]["effect"]["outcome"]=="unavailable"
        assert not select_check([offer("GetResources",base_secret,e["step"])],l,reg)[1]
        assert select_check([offer("GetResources",base_secret,1)],l,reg)[1]
    e=put(l,ex,"GetResources",base_secret)
    assert q.active_receipt(e) is not None and new_native_receipt(l,reg)
    rows.append(dict(test="strict-invalid-wire-not-diagnostic-and-valid-recovery",pass_=True))
    # Frozen compact historical cohort receipts intentionally lack tool/args;
    # no-opt-in must preserve the original references. A newly opted-in
    # ledger is not allowed to turn incomplete/unqualified rows into anchors.
    from cdea_candidate_sets import usable_refs
    compact=[dict(step=1,status="observed"),dict(step=2,status="observed",tool="Read"),
             dict(step=3,status="observed",tool="CheckServiceConnectivity"),dict(step=4,status="error")]
    assert usable_refs(NS(entries=compact))=={1,2}
    assert usable_refs(NS(entries=compact,query_contract=q))==set()
    assert usable_refs(l)=={1,e["step"]}
    from asrs_scheduling import observed_rows
    compact_rows=NS(entries=compact,steps=[NS(observation="synthetic") for _ in compact])
    assert observed_rows(compact_rows)==[(r,"synthetic") for r in compact[:3]]
    compact_rows.query_contract=q
    assert observed_rows(compact_rows)==[]
    assert {r["step"] for r,_ in observed_rows(l)}=={1,e["step"]}
    rows.append(dict(test="compact_legacy_receipt_view_not_requalified",pass_=True))
    (folder/'summary.json').write_text(dump(rows)+'\n');print(dump(dict(passed=len(rows),rows=rows,provider_calls=0,scored=False)))
class OperationalQueryEdgeTests(unittest.TestCase):
    def test_active_unknown_conflict_pending_and_groups(self):
        for legacy in (False,):
            with self.subTest(legacy=legacy),tempfile.TemporaryDirectory(prefix='typed-query-') as d:
                work=Path(d)/'case'
                cmd=[sys.executable,'-B',str(Path(__file__).resolve()),'--out',str(work)]
                if legacy:cmd.append('--legacy')
                p=subprocess.run(cmd,env=dict(os.environ,PYTHONDONTWRITEBYTECODE='1'),capture_output=True,text=True,timeout=120)
                self.assertEqual(p.returncode,0,p.stderr[-4000:])
                summary=json.loads((work/'summary.json').read_text())
                self.assertEqual(len(summary),15);self.assertTrue(all(r['pass_'] for r in summary))

if __name__=='__main__':
    if '--out' in sys.argv:main()
    else:unittest.main()
