"""Single development block. Shape recognition is not an authorization. No registration/writes/network."""
import hashlib,json,re
OWNER='research/rca-evidence-validation-2026-12-14'
REPO='Tdypositive/Cloud-OpsBench';HOME='.github/rca-accounting/v2/validation/'
DOMAIN='rq1-development-triple-v1';ROLE=('A0','K0','KC-parent')
CASE='2ddb6980270336d0ea21';CAPTURE='cd56ba9af64934ac3c13256ec12fec6a31ddd64b'
INPUT='ecd2e61691dd443ad820932364880691a5e2b20377ec92e0a5794951e24527c0'
ROUTE='16aca8f5bc7b53484547cf10cb91f38af0658d762b948f8326e36b518b9ffa00'
RULE='ae67abb880414c842abbd1d6bef38629c02639d75a9d0a9a8468a4e476a02178'
K='5ef2848306eb98294e3e225c0c19ccc4a1acfdf674a0c7392f33895ae259606b'
J='9eb422c55b7e2a2e74436b033f8bfcfa9422a2aa';RESERVE=1385024
CEILING=200;ARM=4000000;CAP=12000000;STOP='seal-arm-continue-frozen-order'
MODEL='qwen3.8-flash';ENDPOINT='https://dashscope.aliyuncs.com/compatible-mode/v1'
class Denied(Exception):pass
def require(x):
    if not x:raise Denied('RQ1 release ineligible')
def canon(x):return (json.dumps(x,sort_keys=True,separators=(',',':'),allow_nan=False,ensure_ascii=True)+'\n').encode()
def dig(x):return hashlib.sha256(canon(x)).hexdigest()
def hexid(x,n):return type(x)is str and re.fullmatch('[0-9a-f]{%d}'%n,x) is not None
def same(a,b):return canon(a)==canon(b)
def study(source,closure):
    require(hexid(source,40) and hexid(closure,64))
    return {'domain':DOMAIN,'case':CASE,'capture':CAPTURE,'source':source,'source_closure':closure,'order':list(ROLE),
      'input_receipt':[51816279527,INPUT],'source_receipt':[51935200277,ROUTE],'scoring_rule':RULE,
      'knowledge_by_role':[None,K,K],'controller_by_role':[False,False,True],'bridge':False,'handoff':False,'asrs':False,
      'model':{'model':MODEL,'temperature':0.0,'max_tokens':4096,'timeout':180,'retries':0,'extra_settings':None},
      'limits':{'models':CEILING,'tools':CEILING,'arm':ARM,'batch':CAP,'branch':30000000},
      'purpose':'nonblind-single-fixed-development-block','outcome_selection':False,'replacement':False}
def bind(s,r):require(r in ROLE);return dig([dig(s),CASE,r])
def slots(s):return [bind(s,r) for r in ROLE for _ in range(CEILING)]
def owner_scope(source,closure,owner_ref):
    require(hexid(owner_ref,64));return {'schema':1,'domain':'specific-rq1-owner-permissions-v1','owner':OWNER,'case':CASE,'capture':CAPTURE,'study_id':dig(study(source,closure)),'decision_ref':owner_ref,
      'permissions':['one-frozen-directory-route-in-private','one-native-input-snapshot-rebuild','three-diagnoses-in-frozen-order','native-visible-output-to-exact-provider','post-reap-one-official-leaf-read','encrypted-new-output-only','trusted-original-finance-fold-and-claim'],
      'provider':ENDPOINT,'model':MODEL,'caps':[ARM,CAP,30000000],'journal_git':J,'p1_unresolved_retained':RESERVE,'retry':False}
def validate_registration(pid,outer,grant,rec,scope,closure):
    require(hexid(pid,64) and isinstance(rec,dict) and isinstance(grant,dict) and isinstance(outer,dict) and isinstance(scope,dict))
    s=study(grant['source_commit'],closure);sid=dig(s);ref=rec.get('reviewed_authority_ref')
    require(same(scope,owner_scope(s['source'],closure,ref)))
    aid=dig({'domain':'one-explicit-owner-rq1-v1','scope':dig(scope),'study':sid})
    require(pid==dig({'schema':2,'domain':'billable-batch','owner':OWNER,'authorization':aid,'study':sid}))
    base={'domain':DOMAIN,'kind':'native','plan_id':pid,'study':s,'owner_scope':dig(scope),'arm_token_cap':ARM,'on_clean_arm_cap':STOP,'accounting':{'journal_git':J,'retain_existing':True,'minimum_unresolved':RESERVE}}
    require(same(outer,base))
    g={'repo':REPO,'owner':OWNER,'plan':pid,'auth_id':aid,'study_id':sid,'source_commit':s['source'],'calls':len(slots(s)),'slots':slots(s),'kind':'native','model':MODEL,'timeout':180,'reserve':RESERVE,'batch_cap':CAP,'arm_token_cap':ARM,'on_clean_arm_cap':STOP,'plan_document_sha256':dig(outer),'output_handling':'encrypted-new-run-only'}
    require(same(grant,g))
    r={k:g[k] for k in ('auth_id','source_commit','calls','batch_cap','arm_token_cap','on_clean_arm_cap','plan_document_sha256')}
    r.update(profile=DOMAIN,authority='specific-owner-grant',reviewed_authority_ref=ref,approval_sha256=dig(g),scope_sha256=dig(scope))
    require(same(rec,r));return s
