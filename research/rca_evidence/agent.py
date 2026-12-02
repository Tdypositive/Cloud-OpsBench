"""Online state and adaptive check execution; no case labels consumed."""
import json
from dataclasses import asdict
from validators import Check, choose_check
from adapter import Record
from semantic import (RULES, CHECKS, decode_json, add_hypotheses,
    filter_assertions, apply_review, proposal_prompt, review_prompt, eligible, prior_reviews, revoke_unreviewed)

def canonical(tool,args):
    return (tool,json.dumps(args,sort_keys=True,ensure_ascii=False,separators=(",",":")))

def ground(template,bindings):
    args={}
    for k,v in template["args"].items():
        if isinstance(v,str) and v.startswith("$"):
            if v[1:] not in bindings: return None
            args[k]=bindings[v[1:]]
        else: args[k]=v
    return args

def choose_for(h, adapter, executed):
    """Use abstract unbound checks for reachability; execute only bound calls.
    All keys are local to the current hypothesis scope. Expected outputs are
    possibilities, never facts. A new binding can enable a later check.
    """
    if h.state=="R" and not h.conflicts: return None
    known=set(h.items)|set(h.bindings)
    rule=RULES[h.mechanism]
    bundles=[]
    if h.state!="S" or h.conflicts:
        bundles += [b["requires"] for b in rule["support"]+rule["refute"]]
    if h.mechanism+".link" not in h.predicates:
        bundles += [b["requires"] for b in rule["attribution"]]
    # Missing candidate bindings and unresolved conflict/competitor reviews
    # may require a different tool observation even after all type IDs exist.
    checks=[]; by_key={}
    for t in CHECKS:
        if t["tool"] not in adapter.catalog: continue
        args=ground(t,h.bindings)
        if args is not None:
            try: adapter.validate(t["tool"],args)
            except ValueError: continue
            key=canonical(t["tool"],args)
            if key in executed: continue
            by_key[key]=(t["tool"],args)
        else:
            key=("unbound",t["id"])
        checks.append(Check(key,frozenset(t["requires"]),frozenset(t["possible_outputs"])))
    # Derived information can unlock real checks only after semantic review.
    # Model the prerequisites conservatively, not as already acquired evidence.
    from semantic import CATALOG
    for d in CATALOG.get("derived_information",[]):
        checks.append(Check(("derive",d["output"]),frozenset(d["requires"]),frozenset([d["output"]])))
    result=choose_check(known,bundles,checks)
    if result and result.key in by_key: return by_key[result.key]
    # If a derivation or unbound placeholder won, find a real executable
    # producer. Also permit distinct evidence sources for semantic review.
    relevant=set().union(*(set(b) for b in bundles)) if bundles else set()
    if h.conflicts or h.state=="C":
        relevant |= set().union(*(set(b["requires"]) for b in rule["support"]+rule["refute"]))
    # Review competitor hints using their mechanism-specific evidence needs.
    for m in rule["competitors"]:
        if "hint:"+m not in h.exclusions:
            relevant |= set().union(*(set(b["requires"]) for b in RULES[m]["support"]+RULES[m]["refute"]+RULES[m]["attribution"]))
    changed=True
    while changed:
        prev=set(relevant)
        for c in checks:
            if c.outputs & relevant: relevant |= c.requires
        changed=prev!=relevant
    ready=[c for c in checks if c.key in by_key and c.requires<=known and c.outputs&relevant]
    best=max(ready,key=lambda c:(len((c.outputs-known)&relevant),len(c.outputs&relevant)),default=None)
    return by_key[best.key] if best else None

class EvidenceAgent:
    def __init__(self,adapter,generate,allowed_targets,namespace,*,max_checks=20,max_candidates=24):
        self.adapter=adapter
        self.generate=generate
        self.allowed_targets=allowed_targets
        self.namespace=namespace
        self.max_checks=max_checks
        self.max_candidates=max_candidates
        self.hypotheses={}
        self.records={}
        self.executed=set()
        self.steps=[]
        self.model_calls=[]
        self.errors=[]

    def _model(self,prompt,stage):
        try:
            result=self.generate(prompt)
            if isinstance(result,str):
                text=result; usage={}
            else:
                text=result["text"]
                usage={k:result.get(k) for k in ("latency","input_tokens","output_tokens")}
            self.model_calls.append({"stage":stage,**usage})
            return decode_json(text)
        except Exception as exc:
            # Do not persist exception messages from the provider; may contain credentials.
            self.errors.append({"stage":stage,"type":type(exc).__name__})
            return None

    def _investigate(self,question):
        proposal=self._model(proposal_prompt(question,self.records,self.hypotheses,self.allowed_targets,self.namespace),"proposal")
        if proposal is None: return False
        add_hypotheses(proposal.get("hypotheses"),self.hypotheses,self.records,self.allowed_targets,self.namespace,self.max_candidates)
        assertions=filter_assertions(proposal.get("assertions"),self.hypotheses,self.records)
        for p in prior_reviews(self.hypotheses):
            prior=filter_assertions([p],self.hypotheses,self.records)
            for checked in prior:
                assertions.append({**checked,"index":len(assertions),"prior":True})
        if assertions:
            review=self._model(review_prompt(question,self.records,self.hypotheses,assertions),"review")
            if review is None: return False
            revoke_unreviewed(assertions,review.get("accepted"),self.hypotheses)
            apply_review(assertions,review.get("accepted"),self.hypotheses,self.records)
        return True

    def _next(self):
        # Conflicts and already-supported mechanisms with missing attribution
        # or alternatives get review priority; insertion order breaks ties.
        hs=sorted(self.hypotheses.values(),key=lambda h: 0 if h.state=="C" or h.conflicts else 1 if h.state=="S" else 2)
        for h in hs:
            choice=choose_for(h,self.adapter,self.executed)
            if choice: return choice
        # Generic inventory only if initial localization insufficient.
        # No fixed per-fault SOP or hidden case category.
        for tool,args in (
            ("GetResources",{"resource_type":"pods","namespace":self.namespace,"output_wide":True}),
            ("GetResources",{"resource_type":"deployments","namespace":self.namespace}),
            ("GetResources",{"resource_type":"services","namespace":self.namespace}),
            ("GetAlerts",{}),("GetClusterConfiguration",{})):
            if canonical(tool,args) not in self.executed:
                try: self.adapter.validate(tool,args)
                except ValueError: continue
                return tool,args
        return None

    def run(self,question):
        # Incident text is useful for candidate discovery but is not a
        # diagnostic observation capable of proving a predicate.
        self.records["question"]=Record("question","Incident",{},self.adapter.snapshot_id,"recorded",question)
        decision="Abstain"; reason="no_feasible_check"; accepted=[]
        for _ in range(self.max_checks+1):
            ok=self._investigate(question)
            accepted=[h for h in self.hypotheses.values() if eligible(h,self.hypotheses)] if ok else []
            if len(accepted)==1:
                decision="Accept"; reason="unique_verified_attribution"; break
            if not ok:
                reason="model_or_review_failure"; break
            if len(self.executed)>=self.max_checks:
                reason="budget_exhausted"; break
            choice=self._next()
            if not choice: break
            tool,args=choice
            self.executed.add(canonical(tool,args))
            obs=self.adapter.execute(tool,args)
            self.records[obs.id]=obs
            self.steps.append({"action_name":tool,"action_input":args,"observation":obs.text,
                               "observation_id":obs.id,"status":obs.status,
                               "decision":"Continue",
                               "states":{h.key:h.state for h in self.hypotheses.values()}})
        prediction=None
        if decision=="Accept":
            h=accepted[0]
            prediction={"fault_object":h.target,"root_cause":h.mechanism}
        return {"decision":decision,"stop_reason":reason,"prediction":prediction,
                "verification_mode":"two_pass_semantic_review_with_numeric_gates",
                "steps_used":len(self.executed),"steps":self.steps,"model_calls":self.model_calls,
                "errors":self.errors,"hypotheses":[{"key":h.key,"state":h.state,"bindings":h.bindings,
                    "items":h.items,"facts":h.facts,"predicates":h.predicates,"exclusions":h.exclusions,
                    "scope_citations":h.scope_citations,"review_history":h.review_history,
                    "scope_verified":h.scope_verified,"binding_conflicts":sorted(h.conflicts)} for h in self.hypotheses.values()],
                "observations":[r.to_dict() for r in self.records.values()]}
