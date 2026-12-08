"""Audit public archived runtime source contracts for native treatment integration.

This command performs no diagnosis, opens no case data, uses no credentials,
and never sends provider requests. Only public implementation code is read.
"""
import inspect
import json
from adapters import REPO, engine


def main():
    with engine(REPO) as runtime:
        kernel=runtime.kernel
        r=kernel.r
        print(json.dumps({"dispatch_source_module":kernel.dispatch.__module__,
                          "dispatch_signature":str(inspect.signature(kernel.dispatch)),
                          "component_hook_signature":str(inspect.signature(runtime.component.ComponentASRS)),
                          "source_audit_only":True,"live_model_requests":0}))
        print("=== DISPATCH ===")
        print(inspect.getsource(kernel.dispatch))
        for name in ("BudgetAdvisor","ReviewView","Settings","with_token_limit"):
            obj=getattr(r,name,None)
            if obj is not None:
                print("=== "+name+" ===")
                print(inspect.getsource(obj))
        for name in ("CaseBudgetModel","BudgetTools","BudgetToolExecutor","CaseToolExecutor"):
            obj=getattr(kernel.core,name,None)
            if obj is not None:
                print("=== "+name+" ===")
                print(inspect.getsource(obj))
        cls=runtime.component.ComponentASRS
        for base in cls.__mro__:
            if base is object:
                continue
            print("=== HOOK "+base.__module__+"."+base.__name__+" ===")
            for name in ("__init__","before_action","after_action","request_review","hold"):
                if name in base.__dict__:
                    print(inspect.getsource(getattr(base,name)))


if __name__=="__main__":
    main()
