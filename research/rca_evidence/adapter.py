"""Isolated replay adapter. Only status of the executed query is exposed."""
import contextlib
import io
import json
import re
from dataclasses import dataclass, asdict
from pathlib import Path
from validators import load

class AccessLog(dict):
    def __init__(self, values):
        super().__init__(values)
        self.hits = []
    def reset(self):
        self.hits.clear()
    def __getitem__(self, key):
        value = super().__getitem__(key)
        self.hits.append(key)
        return value
    def get(self, key, default=None):
        if super().__contains__(key):
            return self[key]
        return default

@dataclass(frozen=True)
class Record:
    id: str
    tool: str
    arguments: dict
    snapshot_id: str
    status: str
    text: str

    def to_dict(self):
        return asdict(self)

def render(value):
    return value if isinstance(value, str) else json.dumps(value, ensure_ascii=False)

# Conservative boundary: reject secret-bearing queries and redact common
# credentials in other results; this is not a general DLP guarantee.
def redact(text):
    text = re.sub(r'(?i)(\b(?:password|passwd|token|api[_-]?key|authorization|secret[_-]?key)\b\s*[:=]\s*)[^\n,}]+', r'\1[REDACTED]', text)
    text = re.sub(r'(?i)(://[^\s:/]+:)[^\s@]+@', r'\1[REDACTED]@', text)
    text = re.sub(r'(?i)(name:\s*[^\n]*(?:password|passwd|token|secret|api[_-]?key)[^\n]*\n\s*value:\s*)[^\n]+', r'\1[REDACTED]', text)
    return text

class SnapshotAdapter:
    def __init__(self, snapshot, snapshot_id, *, variant="v1"):
        if variant not in ("v1","v2"):
            raise ValueError("variant must be v1 or v2")
        self.snapshot = snapshot
        self.snapshot_id = snapshot_id
        self.variant = variant
        self.cache = AccessLog(snapshot.tool_cache)
        self.logs = AccessLog(snapshot.raw_logs)
        snapshot.tool_cache = self.cache
        snapshot.raw_logs = self.logs
        self.calls = 0
        self.listed_files = {}
        self.catalog = {t["name"]: t for t in load("tool_capabilities.json")["tools"]
                        if t["variant"] in ("common", variant)
                        and (snapshot.system == "boutique" or t["name"] not in ("ListCodeFiles","GetSourceCode"))}

    def validate(self, tool, args):
        if tool not in self.catalog or not isinstance(args, dict):
            raise ValueError("unsupported tool or arguments")
        spec = self.catalog[tool]
        if not set(spec["required"]) <= set(args) <= set(spec["required"] + spec["optional"]):
            raise ValueError("argument schema mismatch")
        for k,v in args.items():
            if k in ("show_labels","output_wide","output_yaml"):
                if type(v) is not bool: raise ValueError("invalid flag")
            elif k == "port":
                if type(v) is not int or not 1 <= v <= 65535: raise ValueError("invalid port")
            elif not isinstance(v,str) or not v.strip(): raise ValueError("invalid string argument")
        if tool in ("GetResources","DescribeResource"):
            from tools.snapshot import normalize_resource_type, CLUSTER_SCOPED_RESOURCE_TYPES, YAML_SNAPSHOT_RESOURCES, LABEL_SELECTOR_SUPPORTED_TYPES
            kind = normalize_resource_type(args["resource_type"])
            if not kind: raise ValueError("unknown resource kind")
            if kind not in CLUSTER_SCOPED_RESOURCE_TYPES and not args.get("namespace"):
                raise ValueError("namespace required")
            if kind == "secrets" and (tool == "DescribeResource" or args.get("output_yaml")):
                raise ValueError("secret payload queries disabled")
            if sum(bool(args.get(k)) for k in ("show_labels","output_wide","output_yaml")) > 1:
                raise ValueError("exclusive output modes")
            if args.get("output_yaml") and kind not in YAML_SNAPSHOT_RESOURCES:
                raise ValueError("unsupported YAML type")
            if args.get("label_selector") and (kind not in LABEL_SELECTOR_SUPPORTED_TYPES or args["label_selector"].count("=")!=1):
                raise ValueError("unsupported selector")
        if tool == "GetSourceCode" and args["file_path"] not in self.listed_files.get(args["app_name"],set()):
            raise ValueError("file path not previously observed")
        if tool in ("GetAppYAML","GetServiceDependencies") and args.get("app_name",args.get("service_name")) not in self.snapshot.app_services:
            raise ValueError("unsupported application")
        if tool in ("GetRecentLogs","GetErrorLogs") and args["service_name"] not in self.snapshot.log_services:
            raise ValueError("unsupported log service")
        if tool == "CheckServiceConnectivity" and args["service_name"] not in self.snapshot.connectivity_services:
            raise ValueError("unsupported connectivity service")
        if tool in ("ListCodeFiles","GetSourceCode") and args["app_name"] not in self.snapshot.code_services:
            raise ValueError("unsupported code service")
        if tool == "CheckNodeServiceStatus" and (args["node_name"] not in ("master","worker-01","worker-02","worker-03") or args["service_name"] not in ("kubelet","kube-proxy","containerd","kube-scheduler")):
            raise ValueError("unsupported node/component")

    def execute(self, tool, args):
        self.calls += 1
        oid = "o"+str(self.calls)
        self.cache.reset()
        self.logs.reset()
        try:
            self.validate(tool,args)
            name = "GetResources_v2" if tool == "GetResources" and self.variant == "v2" else tool
            # Suppress native debug prints (cache keys); no index enters state.
            kwargs = dict(args)
            if tool == "DescribeResource":
                kwargs.setdefault("namespace", None)
            with contextlib.redirect_stdout(io.StringIO()):
                value = getattr(self.snapshot,name)(**kwargs)
            text = render(value)
            low = text.strip().lower()
            if low.startswith(("error:", "an unexpected error", "traceback")):
                status = "error"
            elif not (self.cache.hits or self.logs.hits):
                status = "unavailable"
            elif not low:
                status = "ambiguous"
            elif tool == "GetResources" and (args.get("label_selector") or "no resources found" in low or "no matching" in low or "notfound" in low or re.match(r"^no .+ found[.]?$",low)):
                # Filter fallback and empty responses may not prove complete scope.
                status = "ambiguous"
            elif tool == "DescribeResource" and "notfound" in low:
                status = "ambiguous"
            elif tool == "GetRecentLogs" and low.startswith("no recent logs"):
                status = "ambiguous"
            elif tool == "GetErrorLogs" and low.startswith("no error logs"):
                status = "ambiguous"
            else:
                status = "recorded"
            if tool == "ListCodeFiles" and status == "recorded":
                data = json.loads(text)
                self.listed_files[args["app_name"]] = {x["path"] for x in data.get("files",[]) if isinstance(x,dict) and isinstance(x.get("path"),str)}
            return Record(oid,tool,dict(args),self.snapshot_id,status,redact(text))
        except Exception as exc:
            return Record(oid,tool,dict(args) if isinstance(args,dict) else {},self.snapshot_id,"error",type(exc).__name__ + ": " + redact(str(exc)))
