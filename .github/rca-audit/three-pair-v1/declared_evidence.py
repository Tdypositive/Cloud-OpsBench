"""Local-only literal attribution. Never infer a private thought from tool choice."""
import json
from request_cost import H,wire
def citation(frame,request,rawrows):
    try:
        if not(frame and frame['protocol_requested'] is True and frame['prompt_sha256']==H(request['prompt']) and frame['step']==request['round']):return None
        # Only an exact dedicated structured line in the returned, parsed Thought prefix is eligible.
        text=request['text'];thought,sep,_=text.partition('\nAction:');prefix='Evidence-Proposals: '
        menu_head='Visible evidence spans [ID, tool, excerpt]: '
        blocks=[z[len(prefix):] for z in thought.splitlines() if z.startswith(prefix)]
        menus=[z[len(menu_head):] for z in request['prompt'].splitlines() if z.startswith(menu_head)]
        if not sep or len(blocks)!=1 or len(menus)!=1 or frame.get('offered_evidence_spans',0)<=0:return None
        items,menu=json.loads(blocks[0]),json.loads(menus[0]);status=frame.get('protocol_status')
        if status=='explicit_empty' and items==[] and not frame.get('proposals'):return []
        if status!='submitted' or type(items)is not list or len(items)!=1 or len(frame.get('proposals',[]))!=1:return None
        p=frame['proposals'][0]
        if p['status']!='citation_bound_semantics_unverified' or len(p['citations'])!=1:return None
        c=p['citations'][0];ref=c['ref'];t,a,raw,err=rawrows[ref];lo,hi=c['start'],c['end'];q=c['quote']
        if err or ref not in frame['visible_refs'] or type(lo)is not int or type(hi)is not int or not 0<=lo<hi<=len(raw):return None
        if c['tool']!=t or wire(c['arguments'])!=wire(a) or c['observation_sha256']!=H(raw) or raw[lo:hi]!=q or raw.find(q)!=lo or raw.find(q,lo+1)!=-1:return None
        token='ev_'+H(wire(['visible-evidence-span-v1',ref,t,a,H(raw),lo,hi,q]))[:20]
        if sum(row==[token,t,q] for row in menu)!=1:return None
        want=[p.get(k) for k in ('object','mechanism','condition','direction')];axis,direction=want[2:]
        if axis not in ('B','M','L','X') or direction not in ('supports','refutes'):return None
        row=items[0]
        exact=(row==want+[token,p['interpretation']]) if isinstance(row,list) else (isinstance(row,dict) and [row.get(k) for k in ('object','mechanism','condition','direction')]==want and row.get('interpretation')==p['interpretation'] and row.get('citations')==[{'span_id':token}])
        return [[ref,axis,direction]] if exact else None
    except (ValueError,KeyError,TypeError,IndexError,RecursionError,AttributeError):return None
