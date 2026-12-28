"""Offline lexical controls on archived assistant explanation fields. Never dispatch."""
import json
import re

TARGETS = ("name", "app_name", "node_name", "service_name", "pod_name")
VERB = re.compile(r"\b(?:check|inspect|query|get|fetch|list|look at|examine|verify|read|describe|review|retrieve|investigate)\b|检查|查询|查看|读取|核实",re.I)
VETO = re.compile(r"\b(?:not|never|already|without|no need|cannot|can't|don't|won't|checked|queried|inspected|retrieved|previously|avoid)\b|不必|无需|已经|不要|无法",re.I)
SPLIT = re.compile(r"[!?。！？;；\n]|\.(?:\s|$)")
KINDS = {"GetAppYAML":r"\b(?:yaml|manifest[s]?)\b|配置清单",
         "GetClusterConfiguration":r"\bcluster (?:configuration|config|inventory)\b|集群配置",
         "GetErrorLogs":r"\berror logs?\b|错误日志",
         "GetRecentLogs":r"\brecent logs?\b|近期日志"}


def literal(value, phrase):
    return bool(value and re.search(r"(?<![\w.-])"+re.escape(value)+r"(?![\w.-])",phrase,re.I))


def inspect_text(text, key):
    """Name and topic are lexical proxies. Never synthesize missing arguments."""
    tool, encoded = key
    args = json.loads(encoded)
    obj = next((args[k] for k in TARGETS if args.get(k)), None)
    kind = args.get("resource_type")
    cues = set()
    for phrase in SPLIT.split(text or ""):
        named = literal(obj, phrase)
        explicit = literal(tool, phrase)
        category = (bool(re.search(r"\b"+re.escape(kind.rstrip("s"))+r"s?\b", phrase,re.I))
                    if kind else bool(re.search(KINDS.get(tool,r"(?!)"),phrase,re.I)))
        if explicit:
            cues.add("tool_word")
        if named:
            cues.add("object_word")
        if kind=="nodes" and category and re.search(r"\bevents?\b|事件",phrase,re.I):
            cues.add("node_events")
        if VETO.search(phrase) or not VERB.search(phrase):
            continue
        if category or explicit:
            cues.add("topic")
            if named:
                cues.add("scoped")
                if explicit:
                    cues.add("tool_named")
            if not args and explicit:
                cues.add("zero_arg")
    return cues


def matches(prefix, key):
    return set().union(*(inspect_text(text,key) for text in prefix))


def source(result):
    """Require explicit flags. A folder name alone does not certify a baseline."""
    row=result.get("native") if isinstance(result.get("native"),dict) else result
    if row.get("fixture") or any(type(row.get(k))!=bool for k in ("cdea","asrs")):
        return "unknown"
    if row["cdea"] or row["asrs"]:
        return "both" if row["cdea"] and row["asrs"] else ("cdea" if row["cdea"] else "asrs")
    return "baseline" if row.get("native_entry") else "disabled_unconfirmed"


def typed_calls(text, tools):
    """Literal inline ToolName({JSON}) or ToolName: {JSON}. Do not guess parameters."""
    pattern = r"(?<![\w.-])("+"|".join(re.escape(t) for t in sorted(tools))+r")\s*([:(])\s*(?=\{)"
    out=[]
    for m in re.finditer(pattern,text or ""):
        try:
            obj,end=json.JSONDecoder().raw_decode(text,m.end())
        except (ValueError,RecursionError):
            continue
        if isinstance(obj,dict) and (m[2]!="(" or text[end:].lstrip().startswith(")")):
            out.append((m[1],obj))
    return out
