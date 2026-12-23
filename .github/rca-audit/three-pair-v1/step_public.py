"""Strict, prospective/three-subject-permitted anonymous *research* values only; no path or arbitrary string."""
from request_cost import ARMS,need,wire
from step_route import TOOLS,MODES,VER,FAM,first_difference
ACT=('tool','internal','invalid','failed_submit','terminal_submit','unverified_submit','other')
def integer(x,lo,hi):return type(x)is int and lo<=x<=hi
def ident(x):return x is None or integer(x,1,2000)
def observation(x):
    need(type(x)is list and len(x)==2);k,v=x
    if k in ('default_table_rows','bound_manifest_container_count'):need(integer(v,0,500))
    elif k=='same_named_pod_phase':need(v in ('Pending','Running','Succeeded','Failed','Unknown'))
    else:need(k in ('tool_error','no_payload','unknown','not_tool',*('payload_'+t for t in (*set(FAM.values()),'other'))) and v is None)
def linked(ret,tool):
    observation(ret);k=ret[0]
    if k=='default_table_rows':need(tool=='GetResources')
    elif k=='same_named_pod_phase':need(tool=='DescribeResource')
    elif k=='bound_manifest_container_count':need(tool=='GetAppYAML')
    elif k.startswith('payload_'):need(k=='payload_'+FAM.get(tool,'other'))
def validate(x,nrows,max_bytes=16000):
    need(type(x)is dict and set(x)=={'arms','first_comparable_action_difference','shared_exact_native_read_aliases'} and set(x['arms'])==set(ARMS) and len(wire(x).encode())<=max_bytes)
    ks={};refs={}
    for a in ARMS:
        rows=x['arms'][a];keys=[];rd=set();autos=set()
        if rows is None:continue
        need(type(rows)is list and integer(len(rows),1,200) and len(rows)==nrows[a])
        for i,row in enumerate(rows,1):
            need(type(row)is list and len(row)==13)
            j,act,t,qid,target,obs,ret,exp,mode,co,auto,delta,declared=row
            need(type(j)is int and i==j and act in ACT and t in (*TOOLS,'other') and ident(qid) and ident(target) and ident(obs))
            linked(ret,t);need((ret[0]=='not_tool')==(act!='tool'));need(exp is None or type(exp)is bool)
            need((act not in ('failed_submit','terminal_submit','unverified_submit') or t=='Submit') and (t!='Submit' or act in ('failed_submit','terminal_submit','unverified_submit')))
            need(t not in ('Submit','other','ReuseObservation') and act in ('tool','internal') or qid is None and target is None and obs is None)
            need(act!='terminal_submit' or (t=='Submit' and i==len(rows)))
            need(mode in (*MODES,'no_update','not_applicable','unknown') and (co is None or integer(co,2,200)))
            need(type(auto)is list and len(auto)<=200 and type(delta)is list and len(delta)<=500)
            if a==ARMS[0]:need(mode=='not_applicable' and co is None and not auto and not delta)
            for val in auto:
                need(type(val)is list and len(val)==5 and integer(val[0],-2000,-1) and val[1] in (*TOOLS,'other') and ident(val[2]) and (val[4] is None or type(val[4])is bool) and val[0] not in autos);linked(val[3],val[1]);need(val[3][0]!='not_tool');autos.add(val[0])
            for val in delta:need(type(val)is list and len(val)==5 and integer(val[0],-2000,i-1) and (val[0] in autos if val[0]<0 else val[0]>0) and ident(val[1]) and val[2] in ('B','M','L','X') and val[3] in VER and val[4] in VER and val[3]!=val[4])
            need(declared is None or a==ARMS[1] and type(declared)is list and len(declared)<=1)
            if declared:
                z=declared[0];need(type(z)is list and len(z)==3 and integer(z[0],-2000,i-1) and z[0]!=0 and z[1] in ('B','M','L','X') and z[2] in ('supports','refutes'))
            keys.append((t,qid,act))
            if obs is not None:rd.add(obs)
        ks[a]=keys;refs[a]=rd
    d=['unavailable',None];shared=None
    if len(ks)==2:
        d=first_difference(*(ks[a] for a in ARMS))
        shared=sorted(refs[ARMS[0]]&refs[ARMS[1]])
    need(wire(x['first_comparable_action_difference'])==wire(d) and wire(x['shared_exact_native_read_aliases'])==wire(shared))
    return True
