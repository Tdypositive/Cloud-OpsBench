"""Prospective post-worker layout view only. No input files, side effects, or free-text outputs."""
import hashlib,json
REMINDER=("\n\n## Output format reminder\n"
          "Return exactly one action. Use these literal field names at the start of their lines, "
          "without indentation, renaming or omission:\n"
          "Thought: Brief reasoning based on the current evidence.\n"
          "Action: ToolName\n"
          "Action Input: A valid JSON object.\n"
          "Do not add a second action or trailing text. Follow the existing tool schemas and Submit requirements.")
def need(x):
    if not x:raise ValueError('layout unavailable')
def exact_sdk_view(request,autos,intro,mark):
    # Caller has already bound this request to an exact worker trace step, response, and immutable plan.
    raw=request['prompt']
    need(type(raw)is str and isinstance(autos,dict) and isinstance(intro,str) and intro and isinstance(mark,str) and mark and
         type(request.get('prompt_sha256'))is str and hashlib.sha256(raw.encode()).hexdigest()==request['prompt_sha256'] and raw.count(REMINDER)==1)
    if autos:
        need(raw.count(mark)==1 and raw.count(intro)==1 and all(type(j)is int and j<0 for j in autos))
        # The emitted tool argument dictionary's iteration order may differ from the captured receipt's
        # order after persistence. Validate exact wire bytes of the array, then typed argument equivalence.
        left,buf=raw.rsplit(mark,1)
        need(left.endswith(intro+REMINDER))
        def unique(pairs):
            out={}
            for k,v in pairs:
                need(k not in out);out[k]=v
            return out
        def reject(_):raise ValueError('layout unavailable')
        rows=json.loads(buf,object_pairs_hook=unique,parse_constant=reject)
        need(type(rows)is list and len(rows)==len(autos) and
             json.dumps(rows,ensure_ascii=False,separators=(',',':'),allow_nan=False)==buf)
        def argswire(v):
            need(type(v)is dict);return json.dumps(v,ensure_ascii=False,separators=(',',':'),sort_keys=True,allow_nan=False)
        for row,(j,receipt) in zip(rows,autos.items(),strict=True):
            need(type(row)is dict and list(row)==['ref','tool','arguments','observation'] and
                 type(row['ref'])is int and row['ref']==j and type(row['tool'])is str and row['tool']==receipt['tool'] and
                 type(row['observation'])is str and row['observation']==receipt['observation'] and
                 argswire(row['arguments'])==argswire(receipt['arguments']))
        normalized=left[:-len(REMINDER)]+mark+buf
        left,tail=normalized.rsplit(mark,1);rebuilt=left+REMINDER+mark+tail
    else:
        need(mark not in raw and intro not in raw and raw.endswith(REMINDER))
        normalized=raw[:-len(REMINDER)];rebuilt=normalized+REMINDER
    need(rebuilt==raw and REMINDER not in normalized)
    return normalized
