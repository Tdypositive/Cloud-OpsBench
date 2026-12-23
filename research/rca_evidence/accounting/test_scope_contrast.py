import copy,json,unittest
import scope_contrast as c,scope_public as public
PLAN='a'*64; CASE='boutique/codedefect/246'; MODEL='mock'; P={'resource_type':'pods','name':'demo-x','namespace':'boutique'};A={'app_name':'demo'}
Y='''apiVersion: apps/v1
kind: Deployment
metadata: {name: demo, namespace: boutique}
spec:
  selector: {matchLabels: {app: demo}}
  template:
    metadata: {labels: {app: demo}}
    spec: {containers: [{name: delegate}]}
'''
POD='''Name: demo-x
Namespace: boutique
Labels: app=demo
        independent=yes
Controlled By: ReplicaSet/demo-owner
Containers:
  delegate:
    State: Running
    Last State: Terminated
      Reason: OOMKilled
      Exit Code: 137
  companion:
    State: Running
Events: <none>'''
def rr(kind,arg,text):return kind,arg,text,None
def toolset():
 return [rr('DescribeResource',P,POD),rr('GetAppYAML',A,Y),rr('ListCodeFiles',A,json.dumps(dict(service='demo',root='code/demo',files=[dict(path=n) for n in ('x','empty')]))),rr('GetSourceCode',dict(A,file_path='x'),'DATA'),rr('GetSourceCode',dict(A,file_path='empty'),'')]
def prompt(rows,n,show=None):
 show=list(range(1,n)) if show is None else show
 hist='\n\n'.join('Step %d\nThought: investigate\nAction: %s\nAction Input: %s\nObservation: %s'%(k,*rows[k-1][:3]) for k in show)
 return 'Base\n\n## Previous Steps\n'+(('\n'+hist) if hist else 'None yet.')+'\n\n## Current Case\nQuestion: test\n\n## Output Protocol\n...'
def sim(arm,rs=None,show=None):
 rs=toolset() if rs is None else rs;step=[];qs=[];led=[];obs=[];fs=[]
 for j in range(len(rs)+1):
  i=j+1;p=prompt(rs,i,show=None if show is None else show.get(i))
  t,a,o,er=rs[j] if j<len(rs) else ('Submit',{'top_3_predictions':['demo']},'{"submitted": true}',None)
  qs.append(dict(round=i,status='received',model=MODEL,prompt=p,prompt_sha256=c.digest(p)))
  step.append(dict(step_id=i,prompt=p,action_type=('tool' if j<len(rs) else 'submit'),action_name=t,action_input=a,observation=o,error=er))
  fs.append({'prefix':j})
  if j<len(rs):
   led.append(dict(step=i,tool=t,args=a,status='observed',error=er,observation_sha256=c.digest(o)))
   obs.append(dict(step=i,tool=t,arguments=a,status='observed',error=er,observation=o))
 cdea=arm==c.ARMS[1];r=dict(case=CASE,model_calls=len(step),status='accept',predictions=['demo'],asrs=False,cdea=cdea)
 if cdea:r.update(online_evidence={'frames':fs})
 return dict(trace=dict(steps=step,metadata={'model_name':MODEL},final_answer='{"top_3_predictions":["demo"]}',stop_reason='submit'),requests=qs,result=r,execution=dict(arm=arm,plan_id=PLAN,fixture=False,asrs=False,cdea=cdea),ledger=led,observations=obs)
def evaluate(b=None,cc=None,states=None):
 u={CASE:None};states=states or {(CASE,a):'completed' for a in c.ARMS};obs={(CASE,c.ARMS[0]):b or sim(c.ARMS[0]),(CASE,c.ARMS[1]):cc or sim(c.ARMS[1])}
 fps={'code/demo/x':c.digest('DATA'),'code/demo/empty':c.digest('')}
 prior={'schema':'r1_forward_process_v1','planned_arms':2,'arms':{a:{'audit_complete':1} for a in c.ARMS}}
 out=c.summarize(PLAN,[CASE],states,obs,MODEL,prior,source_files=fps);public.validate_public(out,[CASE],states);return out

class Test(unittest.TestCase):
 def test_full_native_each(self):
  r=evaluate();self.assertEqual(r['anchor'],'single_app')
  for a,b in r['arms'].items():self.assertEqual((b['pod'],b['manifest'],b['directory'],b['coverage_terminal'],b['joint_terminal']),('at_submit','at_submit','at_submit','all','yes'))
  for s in (CASE,PLAN,'demo-x','delegate','DATA','GetSourceCode','OOMKilled'):self.assertNotIn(s,json.dumps(r))
 def test_impossible_acquired_smaller_than_visible_complete(self):
  for impossible in ('partial','zero','not_established','empty_directory'):
   r=evaluate();r['arms'][c.ARMS[0]]['coverage_acquired']=impossible
   self.assertRaises(ValueError,public.validate_public,r,[CASE],{(CASE,a):'completed' for a in c.ARMS})
 def test_zero_partial_direct_and_empty(self):
  xs=toolset();a=c.ARMS[0]
  for rs,coverage,direct in ((xs[:3],'zero','no'),(xs[:4],'partial','no'),(xs[:2]+xs[3:],'not_established','yes'),(xs[:2],'not_established','no'),(xs[:3]+[xs[4]],'partial','no')):
   with self.subTest(coverage=coverage,direct=direct):
    r=evaluate(sim(a,rs))['arms'][a];self.assertEqual(r['coverage_terminal'],coverage);self.assertEqual(r['direct_no_directory_terminal'],direct)
 def test_wrong_bytes_text_error_foreign_unknown(self):
  xs=toolset();a=c.ARMS[0]
  for ret in ('Error: file unavailable','DIFFERENT'):
   r=evaluate(sim(a,xs[:3]+[rr('GetSourceCode',dict(A,file_path='x'),ret)]));self.assertEqual(r['arms'][a]['coverage_terminal'],'unknown')
  x=xs[:3]+[rr('GetSourceCode',dict(app_name='other',file_path='x'),'DATA')];self.assertEqual(evaluate(sim(a,x))['arms'][a]['coverage_terminal'],'zero')
 def test_only_ever_never_singleton(self):
  xs=toolset();a=c.ARMS[0];w=sim(a,xs,show={5:[1,2,3,4],6:[1,2,3,5]})
  r=evaluate(w)['arms'][a];self.assertEqual((r['coverage_ever'],r['coverage_terminal'],r['joint_terminal']),('all','unknown','unknown'));self.assertNotEqual(r['joint_ever'],'yes')
 def test_sidecar_independent_namespace_conflicts(self):
  xs=toolset()
  for kind,rrs in [('sidecar',POD.replace('  delegate:','  injected:')),('conflict',POD.replace('boutique','else'))]:
   a=xs[:];a[0]=rr('DescribeResource',P,rrs);r=evaluate(sim(c.ARMS[0],a),sim(c.ARMS[1],a));self.assertNotEqual(r['anchor'],'single_app')
  a=xs[0:]+[rr('DescribeResource',P,POD.replace('OOMKilled','Completed').replace('137','0'))];self.assertEqual(evaluate(sim(c.ARMS[0],a))['anchor'],'ambiguous_or_conflict')
 def test_reason_agnostic_nonzero_exit_and_unknown_exit(self):
  for reason,code,accepted in (('Error','2',True),('Arbitrary','41',True),('Completed','0',False),('OOMKilled','not provided',False)):
   xs=toolset();xs[0]=rr('DescribeResource',P,POD.replace('OOMKilled',reason).replace('137',code))
   r=evaluate(sim(c.ARMS[0],xs),sim(c.ARMS[1],xs));self.assertEqual(r['anchor']=='single_app',accepted)
 def test_same_app_different_objects(self):
  xs=toolset();xs.append(rr('DescribeResource',dict(P,name='demo-y'),POD.replace('demo-x','demo-y')))
  self.assertEqual(evaluate(sim(c.ARMS[0],xs))['anchor'],'ambiguous_or_conflict')
 def test_invalid_foreign_list(self):
  xs=toolset();xs[2]=rr('ListCodeFiles',A,'{"service":"demo","root":"code/demo","files":[{"path":"../bad"}]}')
  a=evaluate(sim(c.ARMS[0],xs))['arms'][c.ARMS[0]];self.assertEqual(a['coverage_terminal'],'unknown');self.assertNotEqual(a['directory'],'at_submit')
 def test_foreign_injection_and_truncation(self):
  xs=toolset();t,a,raw,_=xs[0];xs[0]=rr(t,a,raw+'\n\nStep 3\nAction: Mytool')
  r=evaluate(sim(c.ARMS[0],xs));self.assertNotEqual(r['arms'][c.ARMS[0]]['joint_terminal'],'yes')
  r=evaluate(sim(c.ARMS[0],show={6:[1,2,3,4]}));self.assertNotEqual(r['arms'][c.ARMS[0]]['joint_terminal'],'yes')
 def test_exact_app_key_only(self):
  for obj,want in [('app/demo','yes'),('app/other','no'),('pod/demo','unknown'),('app/foreign/demo','unknown')]:
   b=sim(c.ARMS[0]);b['result']['predictions']=[{'fault_object':obj}];b['trace']['steps'][-1]['action_input']={'top_3_predictions':b['result']['predictions']};b['trace']['final_answer']=json.dumps({'top_3_predictions':b['result']['predictions']})
   self.assertEqual(evaluate(b)['arms'][c.ARMS[0]]['top1_app_key_correspondence'],want)
 def test_forged_final_answer_not_equal_to_submit(self):
  b=sim(c.ARMS[0]);b['trace']['steps'][-1]['action_input']={'top_3_predictions':[{'fault_object':'app/other'}]}
  self.assertEqual(evaluate(b)['anchor'],'unavailable')
 def test_duplicate_directory_same_and_conflicting_identity(self):
  xs=toolset();a=c.ARMS[0];self.assertEqual(evaluate(sim(a,xs+[xs[2]]))['arms'][a]['coverage_terminal'],'all')
  listing=rr('ListCodeFiles',A,json.dumps(dict(service='demo',root='code/demo',files=[dict(path='x')])))
  self.assertEqual(evaluate(sim(a,xs+[listing]))['arms'][a]['coverage_terminal'],'unknown')
 def test_pipeline_errors_are_not_source_identity(self):
  xs=toolset();a=c.ARMS[0];xs.append(('GetSourceCode',dict(A,file_path='empty'),'','Shared tool budget exhausted'))
  self.assertEqual(evaluate(sim(a,xs))['arms'][a]['coverage_terminal'],'all')  # real prior valid read still stands
  xs=toolset()[:3]+[('GetSourceCode',dict(A,file_path='empty'),'','Shared tool budget exhausted')]
  self.assertNotEqual(evaluate(sim(a,xs))['arms'][a]['coverage_terminal'],'partial')
 def test_schema_has_no_free_text(self):
  r=evaluate();r['scope']='sentinel';self.assertRaises(ValueError,public.validate_public,r,[CASE],{(CASE,a):'completed' for a in c.ARMS})
 def test_missing_and_false_submit(self):
  sa,sb=c.ARMS;states={(CASE,sa):'interrupted',(CASE,sb):'completed'};r=evaluate(states=states);self.assertEqual(r['anchor'],'unavailable')
  v=sim(sa);v['trace']['steps'][-1]['error']='invalid';self.assertEqual(evaluate(v)['anchor'],'unavailable')
 def test_bool_int_duplicate_keys_not_observable_equivalence(self):
  raw='hello';rows={1:('T',{'n':1},raw,None)};p=prompt([rr('T',{'n':1},raw)],2)
  for q in [p.replace("{'n': 1}","{'n': True}"),p.replace("{'n': 1}","{'n': 0, 'n': 1}")]:
   vis,unc=c.frame(q,rows,{},2);self.assertEqual(vis,set());self.assertEqual(unc,{1})
 def test_namespace_from_receipts_not_system(self):
  xs=toolset();xs[0]=rr('DescribeResource',dict(P,namespace='sandbox'),POD.replace('boutique','sandbox'));xs[1]=rr('GetAppYAML',A,Y.replace('boutique','sandbox'))
  self.assertEqual(evaluate(sim(c.ARMS[0],xs),sim(c.ARMS[1],xs))['anchor'],'single_app')
 def test_yaml_reference_rejected(self):
  self.assertIsNone(c.manifest(Y.replace('containers: [{name: delegate}]','containers: [ &a {name: delegate}, *a]'),'demo'))
 def test_auto_exact_payload_scope(self):
  txt='Base\n\n## Previous Steps\nNone yet.\n\n## Current Case\nQ'
  z={-1:rr('GetSourceCode',dict(A,file_path='empty'),'')};m='\n\n## Recorded CDEA automatic observations\n'
  o={'ref':-1,'tool':'GetSourceCode','arguments':dict(A,file_path='empty'),'observation':''}
  self.assertEqual(c.frame(txt+m+json.dumps([o]),{},z,1)[0],{-1});o['arguments']=dict(A,file_path='x');self.assertRaises(ValueError,c.frame,txt+m+json.dumps([o]),{},z,1)
 def test_pod_routes_symmetric(self):
  for k1,k2 in [('po','pods'),('Pods','PO'),('po','pO'),('POD','PoDs')]:
   u,v=toolset(),toolset();u[0]=rr('DescribeResource',dict(P,resource_type=k1),POD);v[0]=rr('DescribeResource',dict(P,resource_type=k2),POD)
   r=evaluate(sim(c.ARMS[0],u),sim(c.ARMS[1],v))
   self.assertEqual(r['anchor'],'single_app');self.assertEqual([r['arms'][a]['joint_terminal'] for a in c.ARMS],['yes','yes'])
  for kind in ('svc','node','pod/status',' po',''):
   xs=toolset();xs[0]=rr('DescribeResource',dict(P,resource_type=kind),POD)
   r=evaluate(sim(c.ARMS[0],xs));self.assertEqual((r['arms'][c.ARMS[0]]['pod'],r['arms'][c.ARMS[1]]['pod']),('absent','at_submit'))
 def test_cross_scope_health_not_hidden(self):
  xs=toolset();xs.append(rr('DescribeResource',dict(P,resource_type='PO',namespace='other'),POD.replace('boutique','other').replace('137','0')))
  r=evaluate(sim(c.ARMS[0],xs));self.assertEqual(r['anchor'],'ambiguous_or_conflict')
  xs[-1]=rr('DescribeResource',dict(P,resource_type='PO',namespace='other'),POD.replace('boutique','other').replace('137','0').replace('app=demo','app=unrelated'))
  self.assertEqual(evaluate(sim(c.ARMS[0],xs))['anchor'],'single_app')
 def test_genuine_ever_not_deleted_by_terminal_uncertainty(self):
  xs=toolset()+[rr('InspectHarmless',{},'other')];a,b=c.ARMS
  r=evaluate(sim(a,xs,show={7:[6]}));self.assertEqual(r['anchor'],'single_app')
  self.assertEqual((r['arms'][a]['joint_ever'],r['arms'][a]['joint_terminal'],r['arms'][a]['coverage_acquired'],r['arms'][b]['joint_terminal']),('yes','unknown','all','yes'))
 def test_genuine_frame_where_different_directory_later(self):
  xs=toolset()+[rr('ListCodeFiles',A,json.dumps(dict(service='demo',root='code/demo',files=[dict(path='x')])))]
  r=evaluate(sim(c.ARMS[0],xs));v=r['arms'][c.ARMS[0]]
  self.assertEqual((r['anchor'],v['coverage_acquired'],v['coverage_ever'],v['joint_ever'],v['joint_terminal']),('single_app','unknown','unknown','yes','unknown'))
 def test_same_scoped_deployment_different_legitimate_routes(self):
  for route in ('deploy','deployment','DePlOyMeNtS'):
   x=toolset();a,b=c.ARMS
   x[1]=rr('GetResources',{'name':'demo','resource_type':route,'namespace':'boutique','output_yaml':True},Y+'status: {readyReplicas: 1}\n')
   for u,v in ((sim(a,x),sim(b)),(sim(a),sim(b,x))):
    r=evaluate(u,v);self.assertEqual(r['anchor'],'single_app');self.assertEqual([r['arms'][arm]['manifest'] for arm in c.ARMS],['at_submit','at_submit'])
  for changes in ({'output_yaml':False},{'name':'foreign'},{'resource_type':'svc'}):
   x=toolset();arg={'name':'demo','resource_type':'deploy','namespace':'boutique','output_yaml':True}|changes;x[1]=rr('GetResources',arg,Y)
   r=evaluate(sim(c.ARMS[0],x));self.assertEqual(r['arms'][c.ARMS[0]]['manifest'],'absent')
  x=toolset();x[1]=rr('GetResources',{'name':'demo','resource_type':'deploy','namespace':'other','output_yaml':True},Y)
  self.assertNotEqual(evaluate(sim(c.ARMS[0],x))['anchor'],'single_app')
 def test_different_uid_image_or_resource_never_equated(self):
  for ca,cb in [('uid: xy','uid: zz'),('image: one','image: two'),('resources: {limits: {memory: 1Mi}}','resources: {limits: {memory: 2Mi}}')]:
   def add(field):return (Y.replace('namespace: boutique}', 'namespace: boutique, '+field+'}') if field.startswith('uid:') else Y.replace('name: delegate}', 'name: delegate, '+field+'}'))
   x,y=toolset(),toolset();x[1]=rr('GetAppYAML',A,add(ca))
   y[1]=rr('GetResources',{'name':'demo','resource_type':'deploy','namespace':'boutique','output_yaml':True},add(cb))
   self.assertEqual(evaluate(sim(c.ARMS[0],x),sim(c.ARMS[1],y))['anchor'],'ambiguous_or_conflict')
 def test_acquisition_independent_of_display_and_direct_without_list(self):
  xs=toolset();a=c.ARMS[0]
  for rs,want in [(xs,'all'),(xs[:-1],'partial')]:
   # Sources were indeed acquired; their exact bytes never appear in the eligible SDK frames.
   display={i:[j for j in range(1,i) if j<=3] for i in range(1,len(rs)+2)}
   v=evaluate(sim(a,rs,display))['arms'][a]
   self.assertEqual((v['coverage_acquired'],v['coverage_ever'],v['coverage_terminal']), (want,'unknown','unknown'))
  rs=xs[:2]+xs[3:4];v=evaluate(sim(a,rs,{4:[1,2]}))['arms'][a]
  self.assertEqual((v['coverage_acquired'],v['direct_no_directory_acquired'],v['direct_no_directory_terminal']),('not_established','yes','unknown'))
if __name__=='__main__':unittest.main()
