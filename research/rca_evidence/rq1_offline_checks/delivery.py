"""Development-only, fail-closed observer for the frozen KC driver's physical receipt projection.
Caller must own the genuine driver, native state, and completed SDK HTTP response. No transport or mutation."""
import hashlib
import json

def canon(x):
    return json.dumps(x,ensure_ascii=True,sort_keys=True,separators=(',',':'),allow_nan=False).encode()
def demand(ok):
    if not ok:raise ValueError('inconsistent source')
def sig(tool,args,result,error):
    return hashlib.sha256(canon([tool,args,result,error])).digest()
def strict(raw):
    def pairs(z):
        result={}
        for k,v in z:
            demand(k not in result);result[k]=v
        return result
    return json.loads(raw,object_pairs_hook=pairs,parse_constant=lambda _: demand(False))

class Delivery:
    """An ordinal is local to one physical stream; native step IDs are a different namespace."""
    def __init__(self,driver):
        self.driver=driver;self.scope=driver.scope;self.last=0;self.frames=0;self.repeated=0
        self.healthy=True;self.first={};self.physical={};self.native={};self._episode=None;self._responses=set()
    def _state(self,driver,state):
        demand(driver is self.driver and driver.scope is self.scope and driver.role=='KC-parent')
        demand((self._episode is None or state is self._episode) and type(state.case_id) is str and state.case_id==self.scope.incident and state.metadata.get('namespace')==self.scope.namespace)
        demand(type(state.current_step) is int and state.current_step==len(state.history))
        demand(all(type(r.step_id) is int and r.step_id==i for i,r in enumerate(state.history,1)))
        records=[r for r in state.history if r.action_type=='tool']
        native=[r for r in driver.receipts if r.origin=='native']
        demand(len(records)==len(native))
        actual={}
        for r,n in zip(records,native):
            args=strict(n.args_json)
            demand(sig(r.action_name,r.action_input,r.observation,r.error)==sig(n.tool,args,n.raw,n.error))
            actual[r.step_id]=(canon([n.tool,args]),sig(n.tool,args,n.raw,n.error),n.error is None and isinstance(n.raw,str))
        demand(all(actual.get(i)==v for i,v in self.native.items()))
        physical={}
        for i,n in enumerate(driver.receipts,1):
            demand(type(n.ref) is int and n.ref==i and n.origin in ('automatic','native'))
            physical[i]=(n.origin,sig(n.tool,strict(n.args_json),n.raw,n.error),n.status)
        demand(all(physical.get(i)==v for i,v in self.physical.items()))
        return actual,physical
    def returned(self,driver,state,raw,http):
        """Only after a successful, parsed SDK return. Errors or gaps yield unavailable, never 'no effect'.
        Counts observation in the request, not worker ACK, model notice, acceptance, or a billed settlement."""
        if not self.healthy:return
        try:
            from research.rca_evidence.kc_v4_dev.native import AUTO,compact,diagnostic_packet,pack_digest
            native,physical=self._state(driver,state);step=state.current_step+1;demand(step==self.last+1)
            demand(http.status_code==200 and http.request.method=='POST')
            reply=strict(http.content)
            demand(reply.get('object')=='chat.completion' and isinstance(reply.get('id'),str) and reply['id'] and
                   reply['id'] not in self._responses and reply.get('model')=='qwen3.8-flash' and type(reply['usage']['total_tokens']) is int and reply['usage']['total_tokens']>0)
            demand(canon(strict(http.request.content))==canon(diagnostic_packet(raw,driver.role)))
            key,where,tail,refs=driver.last_projection;prompt=raw['messages'][-1]['content']
            autos=[n for n in driver.receipts if n.origin=='automatic']
            shown=[dict(ref=n.ref,tool=n.tool,arguments=strict(n.args_json),status=n.status,observation=n.raw,error=n.error) for n in autos]
            demand(type(where) is int and 0<=where<=len(prompt) and pack_digest(prompt)==key and
                   tuple(n.ref for n in autos)==refs and prompt[where:]==tail and tail==(AUTO+compact(shown) if shown else ''))
            demand(all(type(i) is int for i in refs) and len(refs)==len(set(refs)))
            first=dict(self.first);repeat=0
            for n in autos:
                row=(canon([n.tool,strict(n.args_json)]),physical[n.ref][1],n.error is None and isinstance(n.raw,str))
                if n.ref not in first:first[n.ref]=(step,*row)
                else:demand(first[n.ref][1:]==row);repeat+=1
            self._episode=state;self._responses.add(reply['id']);self.native,self.physical=native,physical;self.first=first;self.repeated+=repeat;self.last=step;self.frames+=bool(autos)
        except Exception:self.healthy=False
    def finish(self,driver,state):
        """Capture also the action taken in reply to the last SDK frame. No hidden provider call."""
        if not self.healthy:return
        try:
            native,physical=self._state(driver,state);demand(state.current_step==self.last and state.finished)
            self.native,self.physical=native,physical
        except Exception:self.healthy=False
    def summary(self):
        if not self.healthy:return {'coverage':'unknown','adoption':'unknown'}
        prior=same=changed=0
        for step,q,receipt,usable in self.first.values():
            if not usable:continue
            prior+=any(i<step and row==(q,receipt,True) for i,row in self.native.items())
            same+=any(i>=step and row==(q,receipt,True) for i,row in self.native.items())
            changed+=any(i>=step and row[0]==q and row[1]!=receipt and row[2] for i,row in self.native.items())
        return dict(coverage='returned_prefix' if self.last else 'unobserved',returned_steps=self.last,
                    frames_with_display=self.frames,distinct_auto_receipts=len(self.first),redisplays=self.repeated,
                    already_native_identical=prior,later_native_same_content=same,later_native_changed_content=changed,
                    adoption='unknown')
