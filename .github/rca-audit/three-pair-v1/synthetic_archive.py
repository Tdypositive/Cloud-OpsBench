"""Fixture source ONLY: no filesystem, fixtures, labels, secrets or network. Arbitrary test-only subjects."""
import json,hashlib
def synthetic(row):
    case,p=row['case'],row['science_plan'];out={}
    raw=lambda x:json.dumps(x,sort_keys=True,separators=(',',':')).encode()
    h=lambda x:hashlib.sha256(x.encode()).hexdigest()
    for arm,n in zip(('native_baseline','native_cdea'),row['expected_calls'],strict=True):
        c=arm=='native_cdea';requests=[];steps=[];frames=[]
        pred=[{'rank':i,'fault_object':'test/'+str(i),'root_cause':'synthetic'+str(i)} for i in (1,2,3)]
        answer={'top_3_predictions':pred};text=raw(answer).decode()
        for i in range(1,n+1):
            prompt='## Previous Steps\nNone yet.\n\n## Current Case\nSynthetic data only.\n'+str(i)
            stop=i==n;name='Submit' if stop else 'SelectSymptom';args=answer if stop else {'symptom_id':'synthetic'}
            reply='Test fixture only.\nAction: '+name+'\nAction Input: '+raw(args).decode()
            steps.append(dict(step_id=i,action_type='submit' if stop else 'internal',action_name=name,action_input=args,error=None,observation=None,raw_model_output=reply,prompt=prompt,final_answer=text if stop else None,input_tokens=100+i,output_tokens=20))
            requests.append(dict(round=i,status='received',model='qwen3.8-flash',prompt=prompt,prompt_sha256=h(prompt),text=reply,response_id='synthetic-'+arm+str(i),usage={'prompt_tokens':100+i,'completion_tokens':20,'total_tokens':120+i,'completion_tokens_details':{'reasoning_tokens':2},'prompt_tokens_details':{'cached_tokens':0}}))
            frames.append(dict(prefix=0,projection='',mode='initial',synthesis_handoff=False))
        result=dict(case=case,asrs=False,cdea=c,model_calls=n,tools=0,status='accept',predictions=pred)
        if c:result['online_evidence']=dict(frames=frames,state={'E':[],'A':[]})
        trace=dict(case_id=case.split('/')[-1],metadata={'model_name':'qwen3.8-flash'},steps=steps,final_answer=text,stop_reason='submit')
        ex=dict(arm=arm,plan_id=p,fixture=False,cdea=c,asrs=False)
        for k,x in dict(trace=trace,execution=ex,result=result,**({'ledger':[],'observations':[],'advice':[]} if c else {})).items():out[arm,k+'.json']=raw(x)
        out[arm,'model.jsonl']=b'\n'.join(raw(r) for r in requests)+b'\n'
    return out
