"""Describe initial real model response differences without exporting raw private text.

Read the two earliest real responses and parse their archived StepRecords.
Export only numeric lengths, fixed vocabulary tags, and exact matches of
short predefined non-sensitive diagnostic phrases. No raw response/prompt,
arbitrary identifiers, tool payloads, or ground truth leaves the runner.
"""
import argparse
from hashlib import sha256
import json
from pathlib import Path
import re

def read(p):
    return json.loads(p.read_text(encoding="utf-8"))

# Generic, case-independent vocabulary. Labels are authored here and not
# extracted from arbitrary response text.
TERMS={
    "reported_symptom":r"\bsymptom(?:s)?\b",
    "user_report":r"\b(?:user|reported|report)\b",
    "latency":r"\b(?:latency|slow(?:ness)?|response time|delay(?:ed)?)\b",
    "performance":r"\bperformance\b",
    "kubernetes":r"\b(?:kubernetes|k8s)\b",
    "namespace":r"\bnamespace\b",
    "service":r"\bservices?\b",
    "pod":r"\bpods?\b",
    "application":r"\b(?:application|app)\b",
    "alert":r"\b(?:alert(?:s|ing)?|GetAlerts)\b",
    "error_logs":r"\b(?:error logs?|GetErrorLogs)\b",
    "logs":r"\b(?:logs?|GetRecentLogs)\b",
    "source_code":r"\b(?:source code|code|ListCodeFiles|GetSourceCode|code files?)\b",
    "metrics":r"\bmetrics?\b",
    "resource":r"\bresources?\b",
    "cpu":r"\bcpu\b",
    "memory":r"\bmemory\b",
    "network":r"\bnetwork\b",
    "dependency":r"\bdependenc(?:y|ies)\b",
    "configuration":r"\b(?:configuration|config|yaml)\b",
    "root_cause":r"\broot cause\b",
    "investigate":r"\b(?:investigat\w*|diagnos\w*|troubleshoot\w*)\b",
    "start":r"\b(?:first|start|begin|initial(?:ly)?)\b",
    "identify":r"\b(?:identif\w*|determin\w*|find|locat\w*)\b",
    "gather":r"\b(?:gather\w*|collect\w*|retriev\w*|obtain\w*)\b",
    "check":r"\b(?:check\w*|inspect\w*|look\w*|examin\w*)\b",
    "broad_scope":r"\b(?:overall|general|all|broad|overview|initial context)\b",
    "specific_scope":r"\b(?:specific|affected|target(?:ed)?|relevant)\b",
    "correlation":r"\b(?:correlat\w*|relat\w*|associat\w*)\b",
    "uncertainty":r"\b(?:may|might|could|possible|potential|likely)\b",
    "evidence":r"\b(?:evidence|clues?|signal(?:s)?)\b",
    "active":r"\b(?:active|current(?:ly)?|ongoing|firing)\b",
    "severity":r"\b(?:severity|critical|warning)\b",
    "bottleneck":r"\b(?:bottleneck|pressure|overload|throttl\w*)\b",
    "symptom_selection":r"\b(?:SelectSymptom|select(?:ing)? (?:a |the )?symptom)\b",
    "hypothesis":r"\bhypothes(?:is|es)\b",
    "next_step":r"\b(?:next|then|after|before)\b",
}
PHRASES=(
    "root cause","reported symptom","high-level symptom","performance issue",
    "response time","high latency","increased latency","slow response",
    "affected service","affected services","specific service","specific symptoms",
    "active alerts","current alerts","firing alerts","available alerts",
    "check alerts","check the alerts","get alerts","look at alerts",
    "start by checking","start with","first step","first check","first need",
    "gather evidence","initial evidence","more information","potential causes",
    "resource utilization","resource pressure","cpu utilization","cpu usage",
    "cpu throttling","memory usage","error logs","recent logs","source code",
    "list code files","code files","service dependencies","service topology",
    "kubernetes environment","performance degradation","identify the affected",
    "identify any","identify the root cause","narrow down","initial clues",
    "symptom selection","select a symptom","select the symptom","selectsymptom",
)

def inspect(thought):
    if not isinstance(thought,str):
        thought=""
    found=[]
    for label,pattern in TERMS.items():
        matches=list(re.finditer(pattern,thought,re.I))
        if matches:
            found.append((matches[0].start(),label,len(matches)))
    return {"chars":len(thought),"words":len(re.findall(r"\b[\w-]+\b",thought)),
        "terms_in_first_appearance_order":[label for _,label,_ in sorted(found)],
        "term_counts":{label:n for _,label,n in found},
        "matched_fixed_phrases":[p for p in PHRASES if re.search(r"(?<!\w)"+re.escape(p)+r"(?!\w)",thought,re.I)]}

def main(runs,out,round_no):
    path=runs/"boutique/performance/11/native_cdea_asrs"
    trace=read(path/"trace.json")["steps"]
    events=read(path/"reviews.json")
    numbered={a["model_call"] for e in events for a in e.get("review_attempts",[]) if type(a.get("model_call")) is int}
    journal=[json.loads(l) for l in (path/"model.jsonl").read_text().splitlines() if l.strip()]
    diag=[r for r in journal if r["round"] not in numbered and r.get("request_kind")!="performance_semantic_shadow"]
    assert len(diag)==len(trace)
    rows=[]
    for i in range(2):
        step,model=trace[i],diag[i]
        prompt=model["prompt"]
        raw=model["text"]
        assert isinstance(raw,str) and prompt==step["prompt"] and sha256(prompt.encode()).hexdigest()==model["prompt_sha256"]
        thought=step["thought"]
        assert thought is None or isinstance(thought,str)
        # The native parser may intentionally omit malformed/multiline
        # reasoning. Distinguish actual raw pre-action prose from the
        # historical thought field, which is what enters later context.
        action=re.search(r"(?im)^\s*(?:\*\*)?Action\s*:",raw)
        prefix=raw[:action.start()].strip() if action else ""
        prefix=re.sub(r"(?i)^\s*(?:\*\*)?Thought\s*:\s*(?:\*\*)?","",prefix)
        marker="## Recorded CDEA automatic observations\n"
        auto=json.loads(prompt.rsplit(marker,1)[1]) if marker in prompt else []
        row={"step":step["step_id"],"action":step["action_name"],"argument_keys":sorted(step["action_input"]),
             "empty_arguments":step["action_input"]=={},"response_chars":len(raw),
             "response_output_tokens":model["usage"]["completion_tokens"],
             "parsed_thought_present":bool(thought),
             "parsed_thought":inspect(thought),
             "raw_pre_action_text":inspect(prefix),
             "raw_pre_action_present":bool(prefix),
             "thought_exact_substring_of_response":bool(thought and thought in raw),
             "thought_exact_substring_of_next_prompt":bool(thought and thought in diag[i+1]["prompt"]),
             "raw_pre_action_in_next_prompt":bool(prefix and prefix in diag[i+1]["prompt"]),
             "automatic_receipts_in_request":len(auto)}
        rows.append(row)
    report={"round":round_no,"scope":"actual_archived_response_controlled_lexical_analysis",
        "rows":rows,"new_model_requests":0,"new_tool_calls":0}
    out.parent.mkdir(parents=True,exist_ok=True)
    out.write_text(json.dumps(report,sort_keys=True,indent=2))
    print(json.dumps({"response_semantic_summary":report},sort_keys=True),flush=True)

if __name__=="__main__":
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--runs",type=Path,required=True)
    p.add_argument("--out",type=Path,required=True)
    p.add_argument("--round",type=int,required=True)
    a=p.parse_args()
    main(a.runs,a.out,a.round)
