"""Offline probes over an explicit, finite set of registered snapshot reads."""
import json
import re
from evidence_questions97 import tokens, usable
from observation_helpers import field, named, response_status, RESOURCE_NAME
from cdea_actions import validated_arguments
from replay97 import kind, snapshot
from tools.snapshot import SYSTEM_CONFIG

LIST = "GetResources"
DETAIL = "DescribeResource"
TABLES = ("pods", "deployments", "replicasets", "services", "endpoints", "resourcequota",
          "serviceaccounts", "nodes", "events")
CHANNELS = {"GetRecentLogs": "service_name", "GetErrorLogs": "service_name",
            "GetAppYAML": "app_name", "GetServiceDependencies": "service_name"}


def canonical(tool, args, reg, ns):
    opts = validated_arguments(tool, args, reg, ns)
    if opts is None:
        return None
    if "resource_type" in opts:
        resource = kind(opts["resource_type"])
        if not resource or (resource != "nodes" and opts.get("namespace") != ns):
            return None
        opts["resource_type"] = resource
        if resource == "nodes":
            opts.pop("namespace", None)
    return tool, json.dumps(opts, sort_keys=True)


def scope(action):
    tool, value = action
    args = json.loads(value)
    if tool in (LIST, DETAIL):
        return "resource", args.get("namespace"), args["resource_type"], args.get("name"), args.get("label_selector")
    if tool in CHANNELS:
        return "app", args[CHANNELS[tool]]
    return action


def run(action, reg, idx):
    tool, value = action
    args = json.loads(value)
    raw = snapshot(reg, tool, args)
    ok = response_status(raw) == "observed"
    if ok and tool == LIST and args.get("name"):
        rows = [line.split() for line in raw.splitlines() if line.strip()]
        ok = (len(rows)==2 and rows[0][0]=="NAME" and rows[1][0]==args["name"])
    if ok and tool == DETAIL:
        ok = (field(raw, "Name") == args["name"] if args["resource_type"] == "nodes"
              else named(raw, args["namespace"], args["name"]))
    return dict(action_type="tool", action_name=tool, action_input=args, observation=raw,
                step_id=idx, error=None if ok else "no verified observation")


def channels(name, ns, config):
    for tool, key in CHANNELS.items():
        logs = tool in {"GetRecentLogs", "GetErrorLogs"}
        if name in config["log_services" if logs else "app_services"]:
            yield tool, {key:name, **({"namespace":ns} if logs else {})}


def references(prefix, ns, config):
    resources, apps = set(), set()
    known = set(config["app_services"]) | set(config["log_services"])
    for s in prefix:
        a = s["action_input"] or {}
        if not usable(s) or a.get("namespace",ns) != ns:
            continue
        tool, raw = s["action_name"], s["observation"]
        k = kind(a.get("resource_type"))
        if tool in CHANNELS or tool in {"GetAlerts","CheckServiceConnectivity"}:
            apps.update(tokens(raw) & known)
            apps.update({a.get("service_name"), a.get("app_name")} & known)
        if tool == LIST and k in TABLES and not a.get("output_yaml"):
            lines = [line.split() for line in raw.splitlines() if line.strip()]
            if lines and lines[0][0] == "NAME":
                resources.update((k,x[0]) for x in lines[1:] if len(x)>1)
        if tool == DETAIL and k in TABLES and a.get("name") and named(raw, ns, a["name"]):
            resources.add((k, a["name"]))
            owner, _, name = field(raw,"Controlled By").partition("/")
            if kind(owner) in TABLES:
                resources.add((kind(owner),name))
            for name in field(raw,"NewReplicaSet").split()[:1]:
                resources.add(("replicasets",name))
    resources = {(k,n) for k,n in resources if re.fullmatch(RESOURCE_NAME,n)}
    apps.update(n for k,n in resources if k in ("services","deployments") and n in known)
    return resources, apps


def options(prefix, ns, reg, extra=(), system="boutique"):
    config = SYSTEM_CONFIG[system]
    tried = {canonical(s["action_name"],s["action_input"] or {},reg,ns) for s in prefix}
    pool = set()

    def add(tool, **args):
        key = canonical(tool,args,reg,ns)
        if key and key not in tried:
            pool.add(key)

    resources, apps = references(prefix,ns,config)
    for action in extra:
        if action in tried:
            raise ValueError("repeated planner query")
        pool.add(action)
        typ, *info = scope(action)
        if typ == "resource" and info[2] and not info[3]:
            resources.add((info[1], info[2]))
        if typ == "app":
            apps.add(info[0])
    for tool in ("GetAlerts","GetClusterConfiguration"):
        add(tool)
    for k in TABLES:
        add(LIST, resource_type=k, **({} if k=="nodes" else {"namespace":ns}))
    for k, n in resources:
        for t in (LIST,DETAIL):
            add(t, name=n,resource_type=k, **({} if k=="nodes" else {"namespace":ns}))
    for name in apps:
        for tool,args in channels(name,ns,config):
            add(tool,**args)
    return sorted(pool)


def tag(action):
    tool, value = action
    args = json.loads(value)
    if tool not in (LIST, DETAIL):
        return tool
    return tool + "/" + args["resource_type"] + ("/named" if args.get("name") else "/list")


def linked(prefix, ns, pool):
    """Exploratory transfer of the phase 97 static control. Never pick among tied targets."""
    from controls97 import identifiers
    from evidence_questions97 import inventory
    tables, clues, reporters = [], set(), set()
    for s in prefix:
        args = s["action_input"] or {}
        if not usable(s) or args.get("namespace", ns) != ns:
            continue
        if s["action_name"] == "GetErrorLogs":
            if not args.get("service_name") or args.get("namespace") != ns:
                return []
            reporters.add(args["service_name"])
            clues.update(tokens(s["observation"]))
        if s["action_name"] == "GetAlerts":
            clues.update(tokens(s["observation"]))
        if s["action_name"] == LIST and kind(args.get("resource_type")) == "services":
            parsed = inventory(s,ns,kind)
            if parsed:
                tables.append((s["observation"],set(parsed[1])))
    if not reporters or not tables:
        return []
    linked_names = [(names & clues | identifiers(raw,names,clues))-reporters for raw,names in tables]
    if len(linked_names[0])!=1 or any(x!=linked_names[0] for x in linked_names):
        return []
    target, = linked_names[0]
    return [k for k in pool if scope(k)==("app",target)]
