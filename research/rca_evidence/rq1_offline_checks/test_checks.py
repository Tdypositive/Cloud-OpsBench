"""Exercises the observer at actual ModelRunner/harness/ToolExecutor/SDK boundaries, never a provider."""
import argparse,contextlib,copy,io,json,sys
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace as NS
sys.path.insert(0,str(Path(__file__).resolve().parent))
import startup
from delivery import Delivery,canon

D={'resource_type':'deployments','name':'larch','namespace':'imaginary'}
R={'resource_type':'replicasets','name':'violet-rs','namespace':'imaginary'}
DP="""Name: larch
Namespace: imaginary
Replicas: 3 desired | 0 updated | 0 total | 0 available | 3 unavailable
Pod Template:
  Service Account: synthetic-sa
Conditions:
  Type Status Reason
  ReplicaFailure True FailedCreate
NewReplicaSet: violet-rs (0/3 replicas created)
"""
RS="""Name: violet-rs
Namespace: imaginary
Controlled By: Deployment/larch
Replicas: 0 current / 3 desired
Pod Template:
  Service Account: synthetic-sa
Events:
  Type Reason Age From Message
  Warning FailedCreate 2s replicaset-controller error creating: pods is forbidden: exceeded quota: budget, requested: pods=1, used: pods=2, limited: pods=2
"""
def trial(src,tmp,case,observe):
    import httpx,openai
    from episode import native_at
    from research.rca_evidence.kc_v4_dev.native import Driver,Scope,diagnostic_packet
    n=native_at(src);query=lambda a:'DescribeResource:'+json.dumps(a,separators=(',',':'))
    cache={query(D):DP,query(R):RS};(case/'tool_cache.json').write_text(json.dumps(cache))
    def resources():return n.build_tool_registry(n.create_k8s_tools(str(case),system=n.TOOL_SYSTEM['boutique'],fault_category='imaginary'))
    reg=resources();driver=Driver(Scope('fixture-case','fixture-capture','imaginary'),reg,n.ToolExecutor(reg))
    others=Driver(Scope('other','other-capture','imaginary'),reg,n.ToolExecutor(reg))
    skill=n.SymptomDagRegistry.load(n.PROJECT_ROOT/'harness/skills/boutique',expected_system='boutique')
    native_ctx=n.ContextBuilder.from_system_prompt(tools_description=n.render_tools_description(reg),symptom_registry=skill,expected_output=n.build_expected_output(n.TOOL_SYSTEM['boutique']))
    ctx=driver.context(native_ctx);st={}
    class Context:
        def build(self,state):
            st['state']=state
            return ctx.build(state)
    checks={k:Delivery(driver) for k in ('valid','foreign','double')}
    wires=[];responses=(startup.action('DescribeResource',D),startup.action('SelectSymptom',{'symptom_id':'invented-only'}),
                       startup.action('DescribeResource',R),startup.action('Submit',startup.ANSWER))
    def fake(req):
        i=len(wires);startup.need(i<len(responses));wires.append(bytes(req.content))
        return httpx.Response(200,json={'id':'fiction-'+str(i),'object':'chat.completion','created':1,'model':startup.MODEL,
            'choices':[{'index':0,'message':{'role':'assistant','content':responses[i]},'finish_reason':'stop'}],
            'usage':{'prompt_tokens':1,'completion_tokens':1,'total_tokens':2}})
    with openai.OpenAI(api_key='not-a-credential',base_url='https://fixture.invalid/v1',max_retries=0,
                        http_client=httpx.Client(transport=httpx.MockTransport(fake),trust_env=False)) as sdk:
        def send(**raw):
            rsp=sdk.chat.completions.with_raw_response.create(**diagnostic_packet(raw,'KC-parent'));out=rsp.parse();http=rsp.http_response
            if observe:
                state=st['state'];step=state.current_step+1
                for o in checks.values():o.returned(driver,state,raw,http)
                if step==2:
                    checks['foreign'].returned(others,state,raw,http)
                if step==1:
                    checks['double'].returned(driver,state,raw,http)
            return out
        runner=n.ModelRunner.__new__(n.ModelRunner);runner.model_name=startup.MODEL;runner.provider='openai_compatible'
        runner.api_base='https://fixture.invalid/v1';runner.api_key=None;runner.temperature=0.;runner.max_tokens=4096
        runner.timeout=180;runner.enable_thinking=None;runner.client=NS(chat=NS(completions=NS(create=send)))
        h=n.CloudOpsHarness(Context(),runner,n.OutputParser(),driver,NS(save_case_state=lambda state:None),skill)
        state=n.init_case_state(case_id='fixture-case',system_name='boutique',question='A fictional alert.',case_path=str(case),
            max_steps=8,metadata={'namespace':'imaginary','query':'Imaginary.'})
        with contextlib.redirect_stdout(io.StringIO()):state=h.run_case(state)
    startup.need(state.finished and state.stop_reason=='submit' and len(wires)==4)
    if observe:
        for o in checks.values():o.finish(driver,state)
    return wires,[(r.origin,r.tool,r.args_json,r.raw,r.error) for r in driver.receipts],checks['valid'].summary(),checks

def synthetic_edges():
    """Strict wire/ref/chronology controls using complete-shaped synthetic events; separate from native golden."""
    import httpx
    from research.rca_evidence.kc_v4_dev.native import AUTO,compact,pack_digest,Scope,diagnostic_packet
    from research.rca_evidence.kc_v4_dev.kubernetes import Receipt
    def rec(i,orig,a,val='same',err=None):
        return Receipt(i,orig,'DescribeResource',compact(a),None,val,err,None,'outside_parent_view')
    resp_ids=iter(range(1000))
    def fake_http(raw,status=200):
        req=httpx.Request('POST','https://fixture.invalid/v1/chat/completions',json=diagnostic_packet(raw,'KC-parent'))
        return httpx.Response(status,request=req,json={'id':'f'+str(next(resp_ids)),'model':startup.MODEL,'object':'chat.completion','usage':{'total_tokens':2}})
    def frame(d):
        a=[r for r in d.receipts if r.origin=='automatic']
        rows=[dict(ref=r.ref,tool=r.tool,arguments=json.loads(r.args_json),status=r.status,observation=r.raw,error=r.error) for r in a]
        base='invented user text '+AUTO+'not provenance';tail=AUTO+compact(rows) if a else ''
        txt=base+tail;d.last_projection=pack_digest(txt),len(base),tail,tuple(r.ref for r in a)
        raw={'model':startup.MODEL,'temperature':0.,'max_tokens':4096,'messages':[{'role':'user','content':txt}]}
        return raw,fake_http(raw)
    def state(entries):return NS(case_id='fake',metadata={'namespace':'imaginary'},current_step=len(entries),history=entries)
    def step(i,args,value='same'):return NS(step_id=i,action_type='tool',action_name='DescribeResource',action_input=args,observation=value,error=None)
    controls=['normal','wrong-wire-type','wrong-step-type','duplicate-ref','failed-http','wrong-scope','lost-physical',
              'no-projection','duplicate-frame','late-first','unconfirmed-prior','changed','different-query','wrong-state','duplicate-response']
    for mode in controls:
        d=NS(scope=Scope('fake','invented','imaginary'),role='KC-parent',receipts=[]);o=Delivery(d)
        st=state([]);raw,http=frame(d);initial_id=http.json()['id'];o.returned(d,st,raw,http)
        a={'namespace':'imaginary','x':0};a2=dict(a,namespace='different') if mode=='different-query' else dict(a)
        d.receipts.extend([rec(1,'native',a),rec(2,'automatic',a2)])
        hist=[step(1,a)];raw,http=frame(d);st.history=hist;st.current_step=1;who=d
        if mode=='wrong-state':st=copy.copy(st)
        if mode=='duplicate-response':http=httpx.Response(200,request=http.request,json=dict(http.json(),id=initial_id))
        if mode=='wrong-wire-type':
            wire=diagnostic_packet(raw,'KC-parent');wire['temperature']=False
            http=httpx.Response(200,request=httpx.Request('POST','https://fixture.invalid',json=wire),content=http.content)
        if mode=='wrong-step-type':hist[0].step_id=True
        if mode=='duplicate-ref':d.last_projection=(*d.last_projection[:3],(2,2))
        if mode=='failed-http':http=fake_http(raw,503)
        if mode=='wrong-scope':who=copy.copy(d);who.scope=Scope('fake','other','imaginary')
        if mode=='lost-physical':d.receipts.pop(0)
        if mode=='no-projection':d.last_projection=None
        if mode=='duplicate-frame':o.returned(d,st,raw,http)
        if mode=='late-first':st.current_step=2
        if mode=='unconfirmed-prior':hist[0].action_input=dict(a,x=False)
        o.returned(who,st,raw,http)
        if mode not in ('normal','changed','different-query'):
            startup.need(o.summary()=={'coverage':'unknown','adoption':'unknown'});continue
        val='changed' if mode=='changed' else 'same';d.receipts.append(rec(3,'native',a,val))
        hist.append(step(2,a,val));raw,http=frame(d);st.history=hist;st.current_step=2;o.returned(d,st,raw,http);s=o.summary()
        startup.need(s['distinct_auto_receipts']==1 and s['redisplays']==1 and s['adoption']=='unknown')
        startup.need(s['already_native_identical']==int(mode!='different-query'))
        startup.need(s['later_native_same_content']==int(mode=='normal') and s['later_native_changed_content']==int(mode=='changed'))
    return len(controls)

def main():
    ap=argparse.ArgumentParser();ap.add_argument('--repo',type=Path,default=Path(__file__).resolve().parents[3]);a=ap.parse_args();startup.offline_boundary()
    with TemporaryDirectory(prefix='rq1-observer-fiction-') as td:
        tmp=Path(td);src=tmp/'src';startup.sources(a.repo.resolve(),src);startup.versions(src);sys.path[:0]=[str(src/startup.RELEASE),str(src)]
        case=startup.fixture(tmp)
        first=trial(src,tmp,case,False);watched=trial(src,tmp,case,True)
        startup.need(first[:2]==watched[:2]);summary=watched[2]
        startup.need(summary['returned_steps']==4 and summary['frames_with_display']==3 and summary['distinct_auto_receipts']==1 and summary['redisplays']==2 and summary['later_native_same_content']==1 and summary['already_native_identical']==0)
        startup.need(watched[3]['double'].summary()['coverage']=='unknown' and watched[3]['foreign'].summary()['coverage']=='unknown')
        n=synthetic_edges()
    print(json.dumps(dict(two_runs_native_raw_wire_equal=4,physical_returns_equal=len(watched[1]),edge_controls=n,observation=summary),sort_keys=True))
if __name__=='__main__':main()
