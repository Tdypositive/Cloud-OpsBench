"""Prospective current-release observer, closed numeric schema. Empty until exact reviewed registration."""
import hashlib,json,re,base64
TAG='anonymous-typed-source-paired-or-arm-v1'
IDENTITY='native_registered_query_v1'
INQUIRY='typed-local-effect-source-inquiry-v1'
ARMS=('native_baseline','native_cdea')
# No actual assignment is authorized here. A future independently approved control freeze adds exact immutable records.
REGISTERED={}
STATUS=('unknown','completed','unstarted','interrupted','capped_before_send','missing')
ACT=('unknown','tool','internal','invalid','submit_rejected','terminal_submit','unverified_submit','other')
TOOLS=('other','SelectSymptom','Submit','ReuseObservation','CheckNodeServiceStatus','CheckServiceConnectivity','DescribeResource','GetAlerts','GetAppYAML','GetClusterConfiguration','GetErrorLogs','GetRecentLogs','GetResources','GetServiceDependencies','GetSourceCode','ListCodeFiles')
MODE=('unknown','not_applicable','initial','monitor','material_offer','conditional_offer','pause_unchanged')
# Turn rows: action/tool/native exact-read alias/return; mode; stronger context; displayed options; usage P/C/R/K.
# Receipt aliases and app aliases local to current release. Optional values null, small enum/integers only.
ROUND=(4,5,11,3,3,2,3,10,10,10,10,32,32,32,32)
AUTO=(8,5,11,3,8)
# Menu row: round, app alias, clean window count, omitted count, confirmed basis visibility,
# same-response decision, actual listing state, later valid List action, source counts (native,auto,observed,next,ever,terminal,cited), observation coverage.
MENU=(8,10,2,9,2,4,3,2,9,9,9,9,9,9,9,2,9,9,9)
# Sources independently selected outside current menu, not attributed to it, summary counts per arm.
MAX=16384

def need(v):
    if not v:raise ValueError('audit unavailable')
def canon(x):return (json.dumps(x,ensure_ascii=True,sort_keys=True,separators=(',',':'),allow_nan=False)+'\n').encode()
def digest(x):return hashlib.sha256(canon(x)).hexdigest()
def hexid(x,n):return type(x)is str and bool(re.fullmatch('[0-9a-f]{'+str(n)+'}',x))
def integer(v,m,nullable=False):return (nullable and v is None) or type(v)is int and 0<=v<=m
def ordered_arms(role,wrap=None):
    need(type(role)is int and 0<=role<=2)
    return (tuple(wrap['study']['assignments'][0]['arms']) if wrap else ARMS) if role==0 else (ARMS[1],)
def registration(wrap,revision):
    try:
        p=wrap['registration_provenance'];s=wrap['study']
        if p.get('prospective_observer')!=TAG:return None
        d=digest(wrap);row=REGISTERED.get(d)
        need(type(row)is dict and set(row)=={'selection','campaign','role','batch','study','source','case','arms'})
        role=row['role'];need(type(role)is int and 0<=role<=2)
        need(wrap['kind']=='native' and wrap['plan_id']==row['batch'] and s['plan_id']==row['study'] and revision==s['code_revision']==row['source'] and hexid(revision,40) and hexid(row['batch'],64) and hexid(row['study'],64))
        need(p.get('typed_source_observer_selection')==row['selection'] and p.get('typed_source_observer_campaign')==row['campaign'] and type(p.get('typed_source_observer_role'))is int and p.get('typed_source_observer_role')==role and hexid(row['selection'],64) and hexid(row['campaign'],64))
        need(len(s['assignments'])==1);a=s['assignments'][0];arms=tuple(a['arms']);need(a['case']==row['case'] and list(arms)==row['arms'] and re.fullmatch(r'boutique/[a-z_]+/[0-9]+',a['case']))
        need((role==0 and len(arms)==2 and set(arms)==set(ARMS) or role in (1,2) and arms==(ARMS[1],)) and set(s['arms'])==set(arms) and len(s['arms'])==len(arms))
        need(s['stateful_cdea'] is True and s.get('query_identity_version')==IDENTITY and (('typed_source_version' not in s) if role==1 else s.get('typed_source_version')==INQUIRY))
        need(s['model']=='qwen3.8-flash' and type(s['automatic_retries'])is int and s['automatic_retries']==0 and set(s['arm_flags'])==set(arms))
        need(all(s['arm_flags'][z]=={'cdea':z==ARMS[1],'asrs':False} and all(type(v)is bool for v in s['arm_flags'][z].values()) for z in arms))
        need(all(s.get(k,False) is False for k in ('ranked_asrs','adaptive_asrs','joint_asrs','bounded_asrs','selective_asrs','focused_cdea')))
        return role
    except (ValueError,KeyError,TypeError,AttributeError,IndexError,RecursionError,OverflowError):return None

def dump(x):return json.dumps(x,sort_keys=True,separators=(',',':'),allow_nan=False).encode()
def pack(width,rows):
    unit=(sum(width)+7)//8;out=bytearray()
    for row in rows:
        v=0
        for a,w in zip(row,width,strict=True):
            x=0 if a is None else a+1
            need(a is None or type(a)is int and a>=0);need(x<1<<w);v=(v<<w)|x
        out.extend(v.to_bytes(unit,'big'))
    return base64.b64encode(out).decode('ascii')
def unpack(width,s,cap):
    need(type(s)is str and len(s)<=MAX);b=base64.b64decode(s,validate=True);u=(sum(width)+7)//8;need(len(b)%u==0 and len(b)//u<=cap)
    rows=[]
    for i in range(0,len(b),u):
        v=int.from_bytes(b[i:i+u],'big');r=[]
        for w in width[::-1]:
            n=v&((1<<w)-1);r.append(n-1 if n else None);v>>=w
        need(not v);rows.append(r[::-1])
    need(pack(width,rows)==s);return rows

def missing(role,states=None):
    n=2 if role==0 else 1
    return {'schema':'typed_source_v1','role':role,'planned_arms':n,'states':states if states is not None else [0]*n,'arms':[None]*n,'status':'audit-unavailable'}
def blank(role,states):
    r=missing(role,states);r['status']='ok';return r

def totals(rows):
    vals=[[r[-4],r[-3],None if r[-4] is None else r[-4]+r[-3],r[-2],r[-1]] for r in rows]
    a=[sum(v[i] for v in vals) if all(v[i] is not None for v in vals) else None for i in range(5)]
    b=[sum(v[i] is not None for v in vals) for i in (0,3,4)]
    return a,b

def validate(x,role=None,states=None):
    need(type(x)is dict and set(x)=={'schema','role','planned_arms','states','arms','status'} and x['schema']=='typed_source_v1' and type(x['role'])is int and x['role'] in (0,1,2))
    r=x['role'];n=2 if r==0 else 1;need(role is None or r==role);need(type(x['planned_arms'])is int and x['planned_arms']==n and x['status'] in ('ok','audit-unavailable'))
    need(type(x['states'])is list and len(x['states'])==n and all(integer(z,len(STATUS)-1) for z in x['states']) and type(x['arms'])is list and len(x['arms'])==n)
    if states is not None:need(x['states']==[STATUS.index(states[z]) for z in ordered_arms(r)])
    need(len(dump({'typed_source':x}))<=MAX)
    for ai,b in enumerate(x['arms']):
        if b is None:continue
        need(x['status']=='ok' and x['states'][ai]==STATUS.index('completed'))
        need(type(b)is dict and set(b)=={'rows','autos','menus','encoding','usage','coverage','auto_tools','native_tools','source_spontaneous','menu_coverage','source_summary','frame_coverage','visibility_parse_coverage'})
        packed=b['encoding'];need(packed in ('rows','numeric_pack_v1'));rows=b['rows'] if packed=='rows' else unpack(ROUND,b['rows'],200);menus=b['menus'] if packed=='rows' else unpack(MENU,b['menus'],800);autos=b['autos'] if packed=='rows' else unpack(AUTO,b['autos'],200)
        need(type(rows)is list and 0<len(rows)<=200 and type(menus)is list and len(menus)<=800)
        baseline=r==0 and ai==0;off=r==1 or baseline
        for j,z in enumerate(rows,1):
            need(type(z)is list and len(z)==len(ROUND));ac,t,e,ret,mo,strong,show,bv,mv,lv,xv,p,c,rr,k=z
            need(integer(ac,len(ACT)-1) and integer(t,len(TOOLS)-1) and integer(e,2000,True) and e!=0 and integer(ret,3) and integer(mo,len(MODE)-1) and integer(strong,1,True) and integer(show,4,True))
            need((ac==ACT.index('terminal_submit')) <= (j==len(rows)) and (e is None or (ac==1 and ret in (1,3))) and (ac==1 or ret==0))
            if ac in (ACT.index('terminal_submit'),ACT.index('submit_rejected'),ACT.index('unverified_submit')):need(t==TOOLS.index('Submit'))
            need((p is None)==(c is None) and all(integer(w,2147483647,True) for w in (p,c,rr,k)))
            need(p is not None and p+c<=2147483647 and (rr is None or rr<=c) and (k is None or k<=p) or p is None and rr is None and k is None)
            need(all(integer(v,1000,True) for v in (bv,mv,lv,xv)) and (not baseline or all(v is None for v in (bv,mv,lv,xv))))
            if off:need(show is None and strong is None)
        if off:need(not menus)
        prev=0;ids=set();by={}
        for z in menus:
            need(type(z)is list and len(z)==len(MENU));j,aid,win,om,bvis,choice,ls,later,nt,at,obs,nex,ever,term,cite,cov,unx,une,unt=z
            need(type(j)is int and prev<=j<=len(rows) and j>0 and integer(aid,1000) and aid>0 and aid not in ids);ids.add(aid);prev=j
            need(integer(win,2) and win>=1 and integer(om,500) and integer(bvis,1,True) and integer(choice,8) and choice>0 and integer(ls,6,True) and ls!=0 and integer(later,1,True) and integer(cov,1,True))
            need(all(integer(v,200,True) for v in (nt,at,obs,nex,ever,term,cite,unx,une,unt)))
            ac,t=rows[j-1][:2]
            if choice in (1,2):need(ac==ACT.index('tool') and t==TOOLS.index('ListCodeFiles'))
            elif choice in (3,4,5,6,7):need(ac==ACT.index({3:'tool',4:'internal',5:'invalid',6:'submit_rejected',7:'terminal_submit'}[choice]))
            elif choice==8:need(ac in {ACT.index(k) for k in ('unknown','unverified_submit','other')})
            if later==1:need(any(a==ACT.index('tool') and b==TOOLS.index('ListCodeFiles') for a,b,*_ in rows[j:]))
            need((choice==1 and ls is not None) or (choice!=1 and ls is None and cov is None))
            if cov==1:
                need(choice==1 and ls==1)
                need(None not in (nt,at,obs,nex,ever) and obs<=nt+at and nex<=ever<=obs and (term is None or term<=ever) and (cite is None or cite<=ever) and unx==obs-nex and une==obs-ever and unt==(obs-term if term is not None else None))
            else:need(all(v is None for v in (nt,at,obs,nex,ever,term,cite,unx,une,unt)))
            by.setdefault(j,[]).append(choice)
        for j,z in enumerate(rows,1):
            if z[6] is not None:need(z[6]==len(by.get(j,[])))
            elif j in by:need(False)
        need(all(len(vals)<=4 and vals.count(1)<=1 and (2 not in vals or vals.count(1)==1) for vals in by.values()))
        need(type(b['usage'])is list and len(b['usage'])==5 and all(integer(v,200*2147483647,True) for v in b['usage']) and type(b['coverage'])is list and len(b['coverage'])==3 and all(integer(v,200) for v in b['coverage']))
        need(b['usage']==totals(rows)[0] and b['coverage']==totals(rows)[1])
        need(integer(b['native_tools'],200) and integer(b['auto_tools'],200) and (not baseline or b['auto_tools']==0))
        need(type(autos)is list and len(autos)==b['auto_tools']);prev_auto=0;trailing=False
        for z in autos:
            need(type(z)is list and len(z)==len(AUTO));first,t,e,ret,delivered=z
            need(integer(first,len(rows),True) and first!=0 and integer(t,len(TOOLS)-1) and integer(e,2000,True) and e!=0 and integer(ret,3) and integer(delivered,len(rows),True) and delivered!=0)
            need(first is None or (not trailing and prev_auto<=first));trailing=trailing or first is None
            if first is not None:prev_auto=first
            need((e is None or ret==1) and (delivered is None or first is not None and first<=delivered and ret==1))
        sg=b['source_summary'];need(type(sg)is list and len(sg)==15 and all(integer(w,200,i in (10,11,14)) for i,w in enumerate(sg)))
        ln,la,ll,lc,sn,sa,ob,oc,nx,ev,te,ci,unx,une,unt=sg;need(ll+lc<=ln+la and ob+oc<=sn+sa and nx<=ev<=ob and (te is None or te<=ev) and (ci is None or ci<=ev) and (not baseline or la==sa==0 and ci is None) and unx==ob-nx and une==ob-ev and unt==(ob-te if te is not None else None))
        for key in ('frame_coverage','visibility_parse_coverage'):
            cov=b[key];need(type(cov)is list and len(cov)==2 and all(integer(v,200) for v in cov) and cov[1]==len(rows) and cov[0]<=cov[1])
        if baseline:need(b['frame_coverage'][0]==0)
        need(integer(b['source_spontaneous'],200) and type(b['menu_coverage'])is list and len(b['menu_coverage'])==2 and all(integer(v,200) for v in b['menu_coverage']) and b['menu_coverage']==[sum(z[6] is not None for z in rows),len(rows)])
    return True

def fit(x):
    if len(dump({'typed_source':x}))>MAX:
        for b in x['arms']:
            if b:b['rows']=pack(ROUND,b['rows']);b['menus']=pack(MENU,b['menus']);b['autos']=pack(AUTO,b['autos']);b['encoding']='numeric_pack_v1'
    validate(x);return x
