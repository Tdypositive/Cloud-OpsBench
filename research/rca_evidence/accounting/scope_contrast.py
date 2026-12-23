"""Current-plan only, retrospective and cause-blind. Never writes a prompt or action.
Caller supplies already validated same-plan complete blob and only frozen public code-file hashes.
Pod+active-controller label is a separate observation from any code: no build/pod execution credit.
"""
from hashlib import sha256
import ast,collections,json,re
import yaml
from scope_public import ARMS,TYPES,blank,validate_public
def need(x):
 if not x:raise ValueError('invalid cached observation')
def digest(s):return sha256(s.encode('utf-8')).hexdigest()
def unique(pairs):
 out={}
 for k,v in pairs:
  if k in out:raise ValueError('duplicate')
  out[k]=v
 return out
def dec(s):return json.loads(s,object_pairs_hook=unique)
def same(a,b):
 return json.dumps(a,sort_keys=True,ensure_ascii=False,allow_nan=False,separators=(',',':'))==json.dumps(b,sort_keys=True,ensure_ascii=False,allow_nan=False,separators=(',',':'))
def args_repr(s):
 expr=ast.parse(s,mode='eval').body;need(isinstance(expr,ast.Dict))
 for n in ast.walk(expr):
  if isinstance(n,ast.Dict):
   ks=[k.value for k in n.keys if isinstance(k,ast.Constant) and type(k.value) is str]
   need(len(ks)==len(n.keys)==len(set(ks)))
 return ast.literal_eval(expr)
def rooted(p):return type(p) is str and p and not re.search(r'[\\\x00-\x1f\x7f]',p) and all(x not in ('','.','..') for x in p.split('/'))
def noun(x):return type(x) is str and len(x)<=253 and re.fullmatch(r'[a-z0-9](?:[a-z0-9.-]*[a-z0-9])?',x)
class Loader(yaml.SafeLoader):pass
def mapping(loader,node):return unique(loader.construct_pairs(node,deep=True))
Loader.add_constructor('tag:yaml.org,2002:map',mapping)

def manifest_target(t,a):
 # Named, scoped native Deployment YAML; no inference from arbitrary kubectl tables, lists or snippets.
 if t=='GetAppYAML' and noun(a.get('app_name')):return a['app_name'],None
 kind=a.get('resource_type')
 if (t=='GetResources' and isinstance(kind,str) and kind.lower() in ('deploy','deployment','deployments')
     and a.get('output_yaml') is True and noun(a.get('name')) and noun(a.get('namespace'))):
  return a['name'],a['namespace']
 return None

def manifest(raw,app):
 if not isinstance(raw,str) or len(raw)>262144:return None
 try:
  events=list(yaml.parse(raw,Loader=Loader));need(len(events)<12000 and all(not getattr(t,'anchor',None) for t in events))
  docs=list(yaml.load_all(raw,Loader=Loader));ds=[d for d in docs if isinstance(d,dict) and d.get('kind')=='Deployment']
  need(len(ds)==1);d=ds[0];meta=d['metadata'];spec=d['spec'];t=spec['template'];ns=meta['namespace']
  need(d.get('apiVersion')=='apps/v1' and meta.get('name')==app and noun(ns) and t['metadata']['labels'].get('app')==app and spec['selector']['matchLabels'].get('app')==app)
  containers=[r['name'] for r in t['spec']['containers']];need(containers and all(noun(x) for x in containers) and len(set(containers))==len(containers))
  # Count material from either route as nominal workload-template evidence, not identical YAML or a deployed build.
  # Resource quantities are compared literally (a harmless representation difference can yield unknown).
  fields={}
  def record(key,value):
   if value is not None:fields[key]=json.dumps(value,sort_keys=True,ensure_ascii=False,allow_nan=False,separators=(',',':'))
  record('uid',meta.get('uid'));record('selector',spec['selector'])
  for container in t['spec']['containers']:
   for key in ('image','resources'):
    record(container['name']+'/'+key,container.get(key))
  return ns,app,tuple(sorted(containers)),tuple(sorted(fields.items()))
 except (yaml.YAMLError,KeyError,TypeError,ValueError,RecursionError,AttributeError):return None

def ispod(t,a):
 # Frozen snapshot.normalize_resource_type: exactly these three, case-insensitive; do not trim or guess.
 kind=a.get('resource_type')
 return t=='DescribeResource' and isinstance(kind,str) and kind.lower() in ('po','pod','pods')

def pod_identity(row):
 """Independent display of name/namespace and nominal app label, healthy or failed."""
 t,a,s,err=row
 if err or not ispod(t,a) or not isinstance(s,str) or len(s)>524288:return None
 def field(k):
  xs=re.findall(r'(?m)^'+k+r':[ \t]*([^\n]+)$',s);need(len(xs)==1);return xs[0].strip()
 try:
  ns,name=field('Namespace'),field('Name');need((ns,name)==(a.get('namespace'),a.get('name')) and noun(ns) and noun(name))
  lbs=re.search(r'(?ms)^Labels:[ \t]*([^\n]+(?:\n[ \t]+[^\n]*)*)(?=\n\S|\Z)',s);need(lbs)
  apps=[x.strip().partition('=')[2] for x in lbs[1].splitlines() if x.strip().startswith('app=')]
  need(len(apps)==1 and noun(apps[0]))
  return ns,apps[0],name
 except (KeyError,TypeError,ValueError,AttributeError):return None

def pod(row):
 t,a,s,err=row
 if err or not ispod(t,a) or not isinstance(s,str):return None
 if len(s)>524288 or not re.search(r'(?m)^    Last State:[ \t]*Terminated[ \t]*$',s):return None
 try:
  identity=pod_identity(row);need(identity);ns,app,name=identity
  own=re.findall(r'(?m)^Controlled By:[ \t]*([^\n]+)$',s);need(len(own)==1)
  owner=own[0].strip().split('/');need(len(owner)==2 and owner[0]=='ReplicaSet' and noun(owner[1]))
  cs=re.findall(r'(?ms)^Containers:[ \t]*\n(.*?)(?=^\S|\Z)',s);need(len(cs)==1)
  spl=re.split(r'(?m)^  ([a-z0-9][a-z0-9.-]*):[ \t]*$',cs[0])[1:]
  hits=set()
  for namec,b in zip(spl[::2],spl[1::2]):
   parts=re.findall(r'(?ms)^    Last State:[ \t]*Terminated[ \t]*\n((?:      \S[^\n]*(?:\n|$))+)',b)
   if len(parts)>1:return 'unqualified'
   if len(parts)==1:
    exits=re.findall(r'(?m)^      Exit Code:[ \t]*([^\n]+?)[ \t]*$',parts[0])
    if len(exits)!=1 or not re.fullmatch(r'0|[1-9]\d{0,2}',exits[0]) or not 0<=int(exits[0])<=255:return 'unqualified'
    if int(exits[0])!=0:hits.add(namec)
  if not hits:return None
  return ns,app,name,owner[1],tuple(sorted(hits))
 except (KeyError,TypeError,ValueError,AttributeError):return 'unqualified'

def anchors(families):
 """Same-app workload template only disambiguates app vs injected sidecar; never treated as PodSpec proof.
 A single declared app container with same name as the last termination is required; conflicts -> unknown.
 A Pod explicitly tied by label and RS is not proof the currently displayed Deployment owned that RS.
 """
 manifests=collections.defaultdict(set);pods=[];invalid=False;versions=collections.defaultdict(set);pod_namespaces=collections.defaultdict(set)
 for rows in families:
  for row in rows.values():
   t,a,s,err=row
   if ispod(t,a) and a.get('name') and a.get('namespace'):
    versions[(a['namespace'],a['name'])].add(('error','') if err or not isinstance(s,str) else ('observed',digest(s)))
   if err:continue
   ident=pod_identity(row)
   if ident:pod_namespaces[ident[1]].add(ident[0])
   target=manifest_target(t,a)
   if target:
    app,required_ns=target;m=manifest(s,app)
    if m and (required_ns is None or required_ns==m[0]):manifests[m[:2]].add(m[2:])
    else:manifests[('?',app)].add(('invalid',''))
   p=pod(row)
   if p=='unqualified':invalid=True
   elif p:pods.append(p)
 if invalid or any(len(versions[(p[0],p[2])])!=1 for p in pods) or len({(p[0],p[2]) for p in pods})>1:return 'ambiguous_or_conflict',None
 if not pods:return 'none',None
 matches=set();unknown=False
 for ns,app,po,rs,hits in pods:
  ms=manifests.get((ns,app),set())
  if pod_namespaces[app]!={ns} or set(n for n,a in manifests if a==app)!={ns} or not ms:unknown=True;continue
  containers={m for m,fields in ms};facts=collections.defaultdict(set)
  for _,fields in ms:
   for k,v in fields:facts[k].add(v)
  if len(containers)!=1 or any(len(values)>1 for values in facts.values()):unknown=True;continue
  m=next(iter(containers))
  if len(m)!=1:unknown=True;continue
  if m[0] in hits:matches.add((ns,app,m[0]))
 if unknown or len(matches)>1:return 'ambiguous_or_conflict',None
 if not matches:return 'none',None
 return 'single_app',matches.pop()

def classify(row,key,fps):
 t,a,s,err=row;ns,app,cname=key
 target=manifest_target(t,a)
 if target and target[0]==app and target[1] in (None,ns):
  m=manifest(s,app) if not err else None
  return ('manifest',None,False) if not m or m[:2]!=(ns,app) or m[2]!=(cname,) else ('manifest',digest(s),True)
 if t=='DescribeResource' and not err:
  p=pod(row)
  if isinstance(p,tuple) and p[:2]==(ns,app) and cname in p[-1]:return ('pod',digest(s),True)
 if t not in ('ListCodeFiles','GetSourceCode') or a.get('app_name')!=app:return None
 if t=='ListCodeFiles':
  try:
   need(not err and isinstance(s,str));v=dec(s);need(v['service']==app and v['root']=='code/'+app and isinstance(v['files'],list))
   ps=[x['path'] for x in v['files']];need(all(rooted(p) and ('code/'+app+'/'+p) in fps for p in ps) and len(ps)==len(set(ps)))
   return 'directory',tuple(sorted(ps)),True
  except (KeyError,ValueError,TypeError):return 'directory',None,False
 path=a.get('file_path');fp=fps.get('code/'+app+'/'+path) if rooted(path) else None
 return 'source',path,bool(not err and isinstance(s,str) and isinstance(fp,str) and digest(s)==fp)

def frame(prompt,trace_rows,known_auto,cur):
 """Reconcile exact native Step, action, arguments and full raw payload *inside* authoritative history.
 Reject ambiguous injected delimiters. Do not inspect, classify or retain reasoning prose.
 """
 H='## Previous Steps\n';C='\n\n## Current Case\n';M='\n\n## Recorded CDEA automatic observations\n'
 need(type(prompt) is str and prompt.count(H)==1 and prompt.count(C)==1)
 hist=prompt.split(H)[1].split(C)[0];vis=set();uncertain=set()
 if hist.startswith('\nStep '):hist=hist[1:]  # native _build_history_section joins heading and steps with a blank line
 chunks=re.split(r'(?:\A|\n\n)Step ([1-9]\d*)\n',hist)
 need(len(chunks)==1 and hist=='None yet.' or (len(chunks)>1 and not chunks[0]))
 ids=[int(x) for x in chunks[1::2]];need(ids==sorted(set(ids)) and all(x<cur for x in ids))
 by=dict(zip(ids,chunks[2::2]))
 hazard=any(0<k<cur and isinstance(raw,str) and (any(x in raw for x in (H,C,M)) or re.search(r'(?m)^Step [1-9]\d*$',raw)) for k,(t,a,raw,err) in trace_rows.items())
 for k,(t,a,raw,err) in trace_rows.items():
  if k<1 or k>=cur or err:continue
  # Absence from a possibly projected view alone is not a trustworthy negative.
  if hazard or k not in by or not isinstance(raw,str):uncertain.add(k);continue
  block='\n'+by[k]
  if any(x in raw for x in (H,C,M)) or re.search(r'(?m)^(?:Step \d+$|Action: |Action Input: |Observation: )',raw):
   uncertain.add(k);continue
  if block.count('\nAction: ')!=1 or block.count('\nAction Input: ')!=1 or block.count('\nObservation: ')!=1:uncertain.add(k);continue
  p=block.split('\nAction: ',1)[1];act,sep,other=p.partition('\nAction Input: ');astr,op,shown=other.partition('\nObservation: ')
  try: av=args_repr(astr)
  except (ValueError,SyntaxError,RecursionError):uncertain.add(k);continue
  if sep and op and act==t and same(av,a) and shown==raw:vis.add(k)
  else:uncertain.add(k)
 if known_auto:
  need(prompt.count(M)==1);arr=dec(prompt.split(M,1)[1]);need(isinstance(arr,list) and [o['ref'] for o in arr]==list(known_auto))
  for o in arr:
   k=o['ref'];need(type(k) is int and k<0 and set(o)=={'ref','tool','arguments','observation'})
   t,a,s,err=known_auto[k];need(o['tool']==t and same(o['arguments'],a) and same(o['observation'],s))
   if not err:vis.add(k)
 else:need(M not in prompt)
 return vis,uncertain

def prefix(blob,arm,plan,case,model):
 tr=blob['trace'];steps=tr['steps'];qs=blob['requests'];r=blob['result'];ex=blob['execution']
 need(ex['plan_id']==plan and ex['arm']==arm and ex['fixture'] is False and r['case']==case and ex['asrs'] is False and ex['cdea'] is (arm==ARMS[1]) and tr['metadata']['model_name']==model)
 need(len(steps)==len(qs)==r['model_calls'] and len(steps)<=200 and r['asrs'] is False and r['cdea'] is (arm==ARMS[1]))
 if r['status']!='accept' or tr.get('stop_reason')!='submit':return None
 submits=[i for i,s in enumerate(steps,1) if s.get('action_type')=='submit' and not s.get('error')]
 need(submits==[len(steps)] and steps[-1].get('action_name')=='Submit' and [s['step_id'] for s in steps]==list(range(1,len(steps)+1)))
 answer=dec(tr['final_answer']);last=steps[-1]
 need(type(answer) is dict and type(last.get('action_input')) is dict and bool(r['predictions']) and
      same(answer.get('top_3_predictions'),r['predictions']) and same(last['action_input'].get('top_3_predictions'),r['predictions']))
 if last.get('final_answer') is not None:need(same(dec(last['final_answer']).get('top_3_predictions'),r['predictions']))
 rows={s['step_id']:(s['action_name'],s['action_input'],s.get('observation'),s.get('error')) for s in steps if s['action_type']=='tool'}
 led=[];fs=[]
 if arm==ARMS[1]:
  led=blob['ledger'];obs=blob['observations'];fs=r['online_evidence']['frames'];need(len(fs)==len(steps) and len(led)==len(obs)<=200)
  for e,o in zip(led,obs,strict=True):
   k=e['step'];need(type(k) is int and k!=0 and (e['tool'],e['args'],e['status'],e.get('error'),e['observation_sha256'])==(o['tool'],o['arguments'],o['status'],o.get('error'),digest(o['observation'])) and k==o['step'])
   if k>0 and (e['tool'] in ('DescribeResource','GetAppYAML','GetSourceCode','ListCodeFiles') or manifest_target(e['tool'],e['args'])):
    need(k in rows and rows[k][0]==e['tool'] and same(rows[k][1],e['args']) and rows[k][2]==o['observation'] and rows[k][3]==e.get('error'))
   if k<0:need(k not in rows);rows[k]=(e['tool'],e['args'],o['observation'],e.get('error') or (e['status']!='observed'))
 frames=[];old=0
 for i,(s,q) in enumerate(zip(steps,qs,strict=True),1):
  p=q.get('prompt');need(q['round']==i and q['status']=='received' and p==s['prompt'] and q['prompt_sha256']==digest(p) and q['model']==model)
  pref=fs[i-1]['prefix'] if fs else 0;need(old<=pref<=len(led));old=pref
  auto={z['step']:rows[z['step']] for z in led[:pref] if z['step']<0};frames.append(frame(p,rows,auto,i))
 # Do not look at a post-submit row to find an application or inflate inventory.
 eligible={k:v for k,v in rows.items() if 0<k<len(steps) or k<0 and k in {e['step'] for e in led[:old]}}
 return eligible,frames,r['predictions'][0]
def measured(prefix_data,key,fps):
 rows,frames,lead=prefix_data;cls={k:r for k,row in rows.items() if (r:=classify(row,key,fps)) is not None}
 # An error or conflict must never be turned into successful observed evidence by display alone.
 by=collections.defaultdict(set)
 for k,(kind,v,ok) in cls.items():by[kind].add(k)
 def good(v):return {k for k in v if k in cls and cls[k][2]}
 def source_set(v):return {cls[k][1] for k in good(v)&by['source']}
 def amounts(vis,unc):
  valid=good(vis);dirs={cls[k][1] for k in valid&by['directory']};ss=source_set(vis);maybe=unc&by['source']
  uncertain_dir=bool(unc&by['directory'] or any(not cls[k][2] for k in vis&by['directory']))
  if len(dirs)>1 or uncertain_dir:return 'unknown'
  if not dirs:return 'not_established'
  paths=set(next(iter(dirs)))
  if not paths:return 'empty_directory'
  if paths<=ss:return 'all'
  if maybe or any(not cls[k][2] for k in vis&by['source']):return 'unknown'
  return 'partial' if ss&paths else 'zero'
 def direct(vis,unc):
  k=amounts(vis,unc)
  if k=='unknown':return 'unknown'
  if k!='not_established':return 'no'
  if source_set(vis):return 'yes'
  if unc&by['source'] or any(not cls[k][2] for k in vis&by['source']):return 'unknown'
  return 'no'
 def together(vis,unc):
  c=amounts(vis,unc);has=good(vis)
  if c=='all' and all(has&by[k] for k in TYPES):return 'yes'
  if c=='unknown' or any((unc&by[k] or any(not cls[j][2] for j in vis&by[k])) and not has&by[k] for k in TYPES):return 'unknown'
  return 'no'
 def fold(values):return 'yes' if 'yes' in values else ('unknown' if 'unknown' in values else 'no')
 allvis=set.union(*(p[0] for p in frames));allunc=set.union(*(p[1] for p in frames))-allvis;tv,tu=frames[-1]
 v={}
 for kind in TYPES:
  k=by[kind];goodobs=good(k);bad=k-goodobs
  v[kind]=('at_submit' if goodobs&tv else ('unknown' if goodobs&tu else ('earlier_only' if goodobs&allvis else ('unknown' if bad or goodobs&allunc else ('observed_not_visible' if goodobs else 'absent')))))
 v.update(coverage_acquired=amounts(set(rows),set()),direct_no_directory_acquired=direct(set(rows),set()),coverage_ever=amounts(allvis,allunc),coverage_terminal=amounts(tv,tu),direct_no_directory_ever=fold([direct(*p) for p in frames]),direct_no_directory_terminal=direct(tv,tu),joint_ever=fold([together(*p) for p in frames]),joint_terminal=together(tv,tu))
 # This matches declared nominal app key only, not deployed identity or a use-of-evidence test.
 obj=lead.get('fault_object') if type(lead) is dict else None
 v['top1_app_key_correspondence']=('yes' if obj=='app/'+key[1] else 'no') if isinstance(obj,str) and obj.startswith('app/') and noun(obj[4:]) else 'unknown'
 return v

def summarize(plan,ordered_cases,states,blobs,model,prior,*,source_files):
 case,=ordered_cases
 out=dict(schema='anonymous-current-scope-contrast-v2',anchor='unavailable',arms={a:blank() for a in ARMS})
 try:
  need(type(plan) is str and bool(re.fullmatch(r'[a-f0-9]{64}',plan)) and type(source_files) is dict and len(source_files)<=10000 and all(isinstance(k,str) and k.startswith('code/') and rooted(k) and re.fullmatch(r'[a-f0-9]{64}',v) for k,v in source_files.items()))
  need(prior['schema']=='r1_forward_process_v1' and prior['planned_arms']==2 and all(states.get((case,a))=='completed' and prior['arms'][a]['audit_complete']==1 for a in ARMS) and set(blobs)=={(case,a) for a in ARMS})
  ps={a:prefix(blobs[case,a],a,plan,case,model) for a in ARMS}
  if any(p is None for p in ps.values()):
   for a,p in ps.items():
    if p is None:out['arms'][a]=blank('not_applicable')
  else:
   status,key=anchors([p[0] for p in ps.values()]);out['anchor']=status
   if key:out['arms']={a:measured(p,key,source_files) for a,p in ps.items()}
  validate_public(out,ordered_cases,states)
 except (AttributeError,KeyError,TypeError,ValueError,IndexError,RecursionError,OverflowError):
  return dict(schema='anonymous-current-scope-contrast-v2',anchor='unavailable',arms={a:blank() for a in ARMS})
 return out
