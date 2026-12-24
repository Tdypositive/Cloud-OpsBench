"""Prospective current-release observer, closed numeric schema. Empty until exact reviewed registration."""
import hashlib,json,re,base64
TAG='anonymous-typed-source-paired-or-arm-v1'
IDENTITY='native_registered_query_v1'
INQUIRY='typed-local-effect-source-inquiry-v1'
ARMS=('native_baseline','native_cdea')
# No actual assignment is authorized here. A future independently approved control freeze adds exact immutable records.
REGISTERED={
    "0429cbc6439f7363000d28280fe383d1a9f1e69c98eae92e43b2249c44844de8": {
        "arms": [
            "native_cdea"
        ],
        "batch": "9707e90c3299b33b0091d1a7aa5c21618e670bfb8ec0799bc28e23d5f48f0159",
        "campaign": "adf46ba9baaf10a4aa9f96ce5830647d1b60a3b70575b71a24395bc480765468",
        "case": "boutique/codedefect/49",
        "role": 2,
        "selection": "8419eccca2454b59c3eb3adb3310a2994568d8556e163884ef88c40c1cd8aa3d",
        "source": "f28b8be81eed3909f7ecb27622fa45e92f4dc933",
        "study": "2c8328ca74e53b5d80526ea048db3a494466c9e135fb3ddf5717f38217222d6c"
    },
    "070fd1fe1d82af203f7b9839787b6184a77638052c2c316fb5e3847062948dcf": {
        "arms": [
            "native_cdea",
            "native_baseline"
        ],
        "batch": "21e7d80aafa2b37cd5bbe28c25d37a02c3cec67811028f4ee8bf6b32ca86de17",
        "campaign": "adf46ba9baaf10a4aa9f96ce5830647d1b60a3b70575b71a24395bc480765468",
        "case": "boutique/infrastructure/26",
        "role": 0,
        "selection": "8419eccca2454b59c3eb3adb3310a2994568d8556e163884ef88c40c1cd8aa3d",
        "source": "f28b8be81eed3909f7ecb27622fa45e92f4dc933",
        "study": "fd3316f3c2b8ee3f91cef3233d6cbba54dacb2a50593f59cd614fb9fe22daf15"
    },
    "08ce2850f23b60fff4ceba6612eb81eb52e00360be3ccdfb05e6601d3c829a22": {
        "arms": [
            "native_cdea"
        ],
        "batch": "ed12e2efb041c10f5ee96855f23ba229f20f9e506124e9394ff8444959acd71c",
        "campaign": "adf46ba9baaf10a4aa9f96ce5830647d1b60a3b70575b71a24395bc480765468",
        "case": "boutique/codedefect/44",
        "role": 1,
        "selection": "8419eccca2454b59c3eb3adb3310a2994568d8556e163884ef88c40c1cd8aa3d",
        "source": "f28b8be81eed3909f7ecb27622fa45e92f4dc933",
        "study": "299e5d034adbc6c74db1527c4d32d39f440b57ebf642550869d7e82dfa012161"
    },
    "0f04f22af9c7aa0aee60db017e5d07fe51046670dbf2df0c49efffcb0fbaac27": {
        "arms": [
            "native_cdea",
            "native_baseline"
        ],
        "batch": "c9d70ff946f8dfe64ba402fb023459b4f054ccc97c44257e4125ba0e6a47166f",
        "campaign": "adf46ba9baaf10a4aa9f96ce5830647d1b60a3b70575b71a24395bc480765468",
        "case": "boutique/startup/35",
        "role": 0,
        "selection": "8419eccca2454b59c3eb3adb3310a2994568d8556e163884ef88c40c1cd8aa3d",
        "source": "f28b8be81eed3909f7ecb27622fa45e92f4dc933",
        "study": "35f2198b7f5ab378ac69d5e9d5fbd2f38cfe99a4601bb9c537e7e224b13dd566"
    },
    "26a6544581b68188cbbd7871422613d2ce39f703f5d0425bff43a7f20ff54a19": {
        "arms": [
            "native_baseline",
            "native_cdea"
        ],
        "batch": "f44cf1c2e9bf63b3d37635047a78d3d3e40605c37855aae991d98be92e0b843a",
        "campaign": "adf46ba9baaf10a4aa9f96ce5830647d1b60a3b70575b71a24395bc480765468",
        "case": "boutique/service/35",
        "role": 0,
        "selection": "8419eccca2454b59c3eb3adb3310a2994568d8556e163884ef88c40c1cd8aa3d",
        "source": "f28b8be81eed3909f7ecb27622fa45e92f4dc933",
        "study": "1389f68df3c7713d707cc360a57e8374c00c745d95b53e5adcf42c8b75eba741"
    },
    "3a3b8ef9d221f46342ea52c7fd0d59cac52b4776542557d904996377d88621b6": {
        "arms": [
            "native_cdea"
        ],
        "batch": "d74865d3968620fb536109c16e835ae111e23131107e46f246d5b6a44c54517a",
        "campaign": "adf46ba9baaf10a4aa9f96ce5830647d1b60a3b70575b71a24395bc480765468",
        "case": "boutique/codedefect/44",
        "role": 2,
        "selection": "8419eccca2454b59c3eb3adb3310a2994568d8556e163884ef88c40c1cd8aa3d",
        "source": "f28b8be81eed3909f7ecb27622fa45e92f4dc933",
        "study": "6cfe558ff16f2a2e2168c5eedb25370850259eb4a167724639ed2cdef4200f63"
    },
    "5f004c08a09d3213ea9059cb0fee50a224a1a83ce7915182e9d4b8126969215c": {
        "arms": [
            "native_cdea"
        ],
        "batch": "e6c3d3c4991ce85b54b57ec0c8ed81bb59ad7dbba2f32cfc7d133649cc7164c9",
        "campaign": "adf46ba9baaf10a4aa9f96ce5830647d1b60a3b70575b71a24395bc480765468",
        "case": "boutique/codedefect/49",
        "role": 1,
        "selection": "8419eccca2454b59c3eb3adb3310a2994568d8556e163884ef88c40c1cd8aa3d",
        "source": "f28b8be81eed3909f7ecb27622fa45e92f4dc933",
        "study": "6558c0e2ee87b6857a4b57a8df2db63aea8f7275f0358aacbd1130ec3ff6f63c"
    },
    "d7003112d977b7eed2247e6adcf0554d08472f439eddf3b5957a152d3e57f7b7": {
        "arms": [
            "native_baseline",
            "native_cdea"
        ],
        "batch": "862b6c1110601c758c9df44bdf855064b674b6fe0bd26adc5e5942b9485d5a2a",
        "campaign": "adf46ba9baaf10a4aa9f96ce5830647d1b60a3b70575b71a24395bc480765468",
        "case": "boutique/admission/51",
        "role": 0,
        "selection": "8419eccca2454b59c3eb3adb3310a2994568d8556e163884ef88c40c1cd8aa3d",
        "source": "f28b8be81eed3909f7ecb27622fa45e92f4dc933",
        "study": "96698299eb64af3d65e73831716f7e3b946e3956fe8f752ceecbc392df81444b"
    }
}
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
LAYOUT_V2_REGISTERED={
    "169b370112405e105a5be6fce182f7c1a414f80e355e53a9d381e990815e8304": {
        "arms": [
            "native_cdea",
            "native_baseline"
        ],
        "batch": "b8e6b20c962b31fb7f8aa05f89e9041fa61c5fd15e92492b43f9bd3889785d4b",
        "campaign": "adf46ba9baaf10a4aa9f96ce5830647d1b60a3b70575b71a24395bc480765468",
        "case": "boutique/infrastructure/26",
        "role": 0,
        "selection": "8419eccca2454b59c3eb3adb3310a2994568d8556e163884ef88c40c1cd8aa3d",
        "source": "f28b8be81eed3909f7ecb27622fa45e92f4dc933",
        "study": "fd3316f3c2b8ee3f91cef3233d6cbba54dacb2a50593f59cd614fb9fe22daf15"
    },
    "62b280bb3e476ff88810f893e3c50f8a7fbe1bd04fabc820973016a000b7179b": {
        "arms": [
            "native_baseline",
            "native_cdea"
        ],
        "batch": "e90869618a2bb3232bf3cfc981a6d4f3726aba44eb9d1d410b25f4193e2d710f",
        "campaign": "adf46ba9baaf10a4aa9f96ce5830647d1b60a3b70575b71a24395bc480765468",
        "case": "boutique/admission/51",
        "role": 0,
        "selection": "8419eccca2454b59c3eb3adb3310a2994568d8556e163884ef88c40c1cd8aa3d",
        "source": "f28b8be81eed3909f7ecb27622fa45e92f4dc933",
        "study": "96698299eb64af3d65e73831716f7e3b946e3956fe8f752ceecbc392df81444b"
    },
    "9fc50798121095281401fb8a0c4cdae16694ad96aec98c075001e22e851f977f": {
        "arms": [
            "native_cdea"
        ],
        "batch": "d70ca326e3a729e26fa42a35ab780b0a3bd7f76c9cf44f97a403d5c7368fff64",
        "campaign": "adf46ba9baaf10a4aa9f96ce5830647d1b60a3b70575b71a24395bc480765468",
        "case": "boutique/codedefect/49",
        "role": 1,
        "selection": "8419eccca2454b59c3eb3adb3310a2994568d8556e163884ef88c40c1cd8aa3d",
        "source": "f28b8be81eed3909f7ecb27622fa45e92f4dc933",
        "study": "6558c0e2ee87b6857a4b57a8df2db63aea8f7275f0358aacbd1130ec3ff6f63c"
    },
    "ba2aae877209a96bf3cb05c50801f4f1a9956687a1ed7fafa063d56bd1529334": {
        "arms": [
            "native_cdea"
        ],
        "batch": "ded3323868aca7a0a634de14baf0f1a3acaef6ab8fda6c7b8524b7d94f60dc86",
        "campaign": "adf46ba9baaf10a4aa9f96ce5830647d1b60a3b70575b71a24395bc480765468",
        "case": "boutique/codedefect/49",
        "role": 2,
        "selection": "8419eccca2454b59c3eb3adb3310a2994568d8556e163884ef88c40c1cd8aa3d",
        "source": "f28b8be81eed3909f7ecb27622fa45e92f4dc933",
        "study": "2c8328ca74e53b5d80526ea048db3a494466c9e135fb3ddf5717f38217222d6c"
    }
}
LAYOUT_V2="canonical-shared-reminder-v2"
def layout_v2_registered(wrap,role):
    # The existing exact wrapper registration (not a role label alone) must approve the change in measurement.
    if type(role)is not int or role not in (0,1,2):return False
    return (wrap.get('registration_provenance') or {}).get('typed_source_observer_layout')==LAYOUT_V2 and wrap['study'].get('shared_output_protocol') is True and registration(wrap,wrap['study']['code_revision'])==role
def version_report(x,v2,old_counts=None,span_coverage=None):
    if not v2:return x
    n=x['planned_arms']
    counts=old_counts if old_counts is not None else [None]*n
    spans=span_coverage if span_coverage is not None else [None]*n
    out=dict(x,schema='typed_source_v2',legacy_sdk_menu_counts=[pack((3,),[[v] for v in row]) if row is not None else None for row in counts],
             source_citation_menu_coverage=spans)
    if len(dump({'typed_source':out}))>MAX:
        arms=[]
        for b in out['arms']:
            if b is not None and b['encoding']=='rows':
                b=dict(b,rows=pack(ROUND,b['rows']),menus=pack(MENU,b['menus']),autos=pack(AUTO,b['autos']),encoding='numeric_pack_v1')
            arms.append(b)
        out=dict(out,arms=arms)
    validate(out,layout_v2=True)
    return out
def registration(wrap,revision):
    try:
        p=wrap['registration_provenance'];s=wrap['study']
        if p.get('prospective_observer')!=TAG:return None
        if 'typed_source_observer_layout' in p:need(p['typed_source_observer_layout']==LAYOUT_V2 and s.get('shared_output_protocol') is True)
        d=digest(wrap);table=LAYOUT_V2_REGISTERED if 'typed_source_observer_layout' in p else REGISTERED;row=table.get(d)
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

def validate(x,role=None,states=None,*,layout_v2=False):
    need(type(layout_v2)is bool)
    if layout_v2:
        need(type(x)is dict and x.get('schema')=='typed_source_v2' and len(dump({'typed_source':x}))<=MAX)
        old=x.get('legacy_sdk_menu_counts');spans=x.get('source_citation_menu_coverage')
        arms=x.get('arms');r=x.get('role');need(type(r)is int and r in (0,1,2) and type(arms)is list and len(arms)==(2 if r==0 else 1))
        need(type(old)is list and type(spans)is list and len(old)==len(arms)==len(spans))
        for ai,b in enumerate(arms):
            baseline=r==0 and ai==0
            if b is None:need(old[ai] is None and spans[ai] is None);continue
            rs=b['rows'] if b['encoding']=='rows' else unpack(ROUND,b['rows'],200)
            need(type(rs)is list and 0<len(rs)<=200)
            if baseline or r==1:need(old[ai] is None)
            else:
                sr=unpack((3,),old[ai],200)
                need(len(sr)==len(rs) and all(integer(row[0],4,True) for row in sr))
            if baseline:need(spans[ai] is None)
            else:
                need(type(spans[ai])is list and len(spans[ai])==3 and all(integer(i,200) for i in spans[ai]) and sum(spans[ai])==len(rs))
                ms=b['menus'] if b['encoding']=='rows' else unpack(MENU,b['menus'],800)
                if b['source_summary'][11] or any(z[14] for z in ms):need(spans[ai][1]>0)
                if r!=1:
                    matched={z[0] for z in ms if z[5]==1}
                    need(b['source_spontaneous']<=sum(z[0]==ACT.index('tool') and z[1]==TOOLS.index('ListCodeFiles') and
                        z[6] is not None and j not in matched for j,z in enumerate(rs,1)))
        x={k:v for k,v in x.items() if k not in ('legacy_sdk_menu_counts','source_citation_menu_coverage')};x=dict(x,schema='typed_source_v1')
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
