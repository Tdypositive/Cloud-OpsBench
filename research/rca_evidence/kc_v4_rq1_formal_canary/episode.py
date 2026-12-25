"""Common native state machine; the reference and actual OS child never physically execute a tool twice."""
import importlib.util,json,sys
from pathlib import Path
from types import SimpleNamespace as NS
from contract import CASE,NAMESPACE,MODEL,ENDPOINT,dig,need,raw_bytes,sha,check_loaded,PROFILES,registry_digest


class StopEpisode(BaseException):
    """No SDK response. Do not let the native invalid-action recovery convert this to another turn."""


def native_at(src):
    sys.path.insert(0,str(src))
    root=src/"agents/cloudops_skill_agent"
    sys.path.insert(0,str(root))
    sp=importlib.util.spec_from_file_location("_rq1_native_main",root/"run.py")
    n=importlib.util.module_from_spec(sp);sp.loader.exec_module(n)
    need(Path(n.CloudOpsHarness.run_case.__code__.co_filename).resolve()==root/"harness/harness.py","unexpected native implementation")
    return n


def prepare(src,case,study,role,exchange):
    from openai.types.chat import ChatCompletion
    from research.rca_evidence.kc_v4_dev import native as parent
    n=native_at(src)
    meta=json.loads((case/"metadata.json").read_bytes());ns=str(meta.get("namespace") or n.DEFAULT_NAMESPACE["boutique"]);query=str(meta.get("query") or "")
    need(study["namespace"]==ns,"captured namespace mismatch")
    reg=n.build_tool_registry(n.create_k8s_tools(str(case),system=n.TOOL_SYSTEM["boutique"],fault_category=PROFILES[study["node_profile"]]))
    native_exec=n.ToolExecutor(reg)
    class Broker:
        tool_registry=reg
        def execute(self,tool,args):
            # Both copies propose identical native or automatic queries. Only the trusted parent
            # runs its registered native executor; the immutable return is broadcast once.
            return exchange({"kind":"tool","tool":tool,"args":args})
    skill=n.SymptomDagRegistry.load(n.PROJECT_ROOT/"harness/skills/boutique",expected_system="boutique")
    ctx=n.ContextBuilder.from_system_prompt(tools_description=n.render_tools_description(reg),symptom_registry=skill,expected_output=n.build_expected_output(n.TOOL_SYSTEM["boutique"]))
    scope=parent.Scope(CASE,study["capture"],ns);num=0
    drv=parent.Driver(scope,reg,Broker(),role=role,tool_limit=study["limits"]["tools"],can_deliver=lambda:num<study["limits"]["models"])
    def send(**raw):
        nonlocal num
        frame=drv.last_projection;orig=raw["messages"][-1]["content"]
        qualified=bool(frame and parent.pack_digest(orig)==frame[0] and orig[frame[1]:]==frame[2])
        refs=[] if role!="KC-parent" else list(frame[3]) if qualified else None
        need(refs is not None,"unbound parent evidence source")
        response=exchange({"kind":"sdk","raw":raw,"raw_order_sha":sha(raw_bytes(raw)),"refs":refs,"registry":reg_hash})
        ans=ChatCompletion.model_validate(response)
        num+=1
        return ans
    # Official ModelRunner.generate/build_request; do not construct a second credentialed SDK client.
    runner=n.ModelRunner.__new__(n.ModelRunner);runner.model_name=MODEL;runner.provider="openai_compatible";runner.api_base=ENDPOINT
    runner.api_key=None;runner.temperature=0.0;runner.max_tokens=4096;runner.timeout=180;runner.enable_thinking=None
    runner.client=NS(chat=NS(completions=NS(create=send)))
    reg_hash=registry_digest(reg);need(reg_hash==study["registry"],"unbound real native registry")
    # A logger changes only trace storage, not policy, native state, prompt, parser or tool semantics.
    logger=NS(save_case_state=lambda state:None)
    h=n.CloudOpsHarness(drv.context(ctx),runner,n.OutputParser(),drv,logger,skill)
    def run():
        st=n.init_case_state(case_id="90123456",system_name="boutique",question=f"The Kubernetes environment in namespace `{ns}` is experiencing a fault. A high-level symptom has been reported: '{query}'. Diagnose the root cause of this incident.",case_path=str(case),max_steps=study["limits"]["models"],metadata=dict(namespace=ns,query=query,fault_category=PROFILES[study["node_profile"]],model_name=MODEL))
        st=h.run_case(st)
        last=st.history[-1] if st.history else None
        done={"kind":"done","reason":st.stop_reason,"answer":st.final_answer,"valid":bool(last and last.action_type=="submit" and not last.error and st.finished),"sdk":num,"local_tools":drv.charged}
        exchange(done)
    check_loaded(src);return run,native_exec
