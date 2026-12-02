"""Standalone runner using the original Cloud-OpsBench snapshot interfaces.

Only incident query and namespace are read from metadata. Model prompts never
include case directory, metadata labels, golden trajectories or cache keys.
"""
import argparse
import json
import os
from pathlib import Path
import sys
import uuid

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0,str(ROOT/"agents"/"cloudops_agent"))
from tools.snapshot import KubernetesTools
from runtime.contracts import SYSTEM_VALID_SERVICES, VALID_NODES
from runtime.llm import ModelRunner
from adapter import SnapshotAdapter, redact
from agent import EvidenceAgent

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--case",required=True,type=Path)
    p.add_argument("--system",required=True,choices=["boutique","trainticket","train-ticket"])
    p.add_argument("--variant",required=True,choices=["v1","v2"],help="Match the baseline's exposed GetResources schema; never infer fault label from variant.")
    p.add_argument("--model",required=True)
    p.add_argument("--api-base",default=os.environ.get("OPENAI_BASE_URL","https://api.openai.com/v1"))
    p.add_argument("--max-checks",type=int,default=20)
    p.add_argument("--max-tokens",type=int,default=8192)
    p.add_argument("--output",required=True,type=Path)
    p.add_argument("--query",help="Optional reported symptom instead of metadata query")
    a=p.parse_args()
    if a.max_checks<0 or a.max_tokens<1: p.error("invalid budget")
    api_key=os.environ.get("OPENAI_API_KEY")
    if not api_key: p.error("Set OPENAI_API_KEY in environment; do not commit credentials.")
    system="train-ticket" if a.system in ("trainticket","train-ticket") else "boutique"
    if system=="train-ticket" and a.variant!="v2": p.error("TrainTicket baseline uses v2")
    # Allowlist just two public input fields; no category or answer enters agent.
    meta=json.loads((a.case/"metadata.json").read_text(encoding="utf-8"))
    namespace=str(meta.get("namespace") or system)
    query=redact(a.query or str(meta.get("query") or ""))
    del meta
    if not query.strip(): p.error("missing reported symptom")
    snapshot=KubernetesTools(str(a.case),system=system,namespace=namespace)
    adapter=SnapshotAdapter(snapshot,uuid.uuid4().hex,variant=a.variant)
    allowed={"app":set(SYSTEM_VALID_SERVICES[system]),"node":set(VALID_NODES),"namespace":{namespace}}
    model=ModelRunner(model_name=a.model,provider="openai_compatible",api_base=a.api_base,api_key=api_key,temperature=0,max_tokens=a.max_tokens)
    result=EvidenceAgent(adapter,model.generate,allowed,namespace,max_checks=a.max_checks).run(query)
    result["system"]=system
    result["variant"]=a.variant
    result["model"]=a.model
    result["case_id"]=a.case.name
    a.output.parent.mkdir(parents=True,exist_ok=True)
    a.output.write_text(json.dumps(result,ensure_ascii=False,indent=2),encoding="utf-8")
    print(json.dumps({k:result[k] for k in ("decision","stop_reason","prediction","steps_used")},ensure_ascii=False))

if __name__=="__main__":
    main()
