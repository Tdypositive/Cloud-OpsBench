"""Sole first R1 launch entry. Set by the reviewed GitHub workflow only."""
import argparse
import ast
import json
import os
from pathlib import Path
import sys

import r1_terminal_history as h
from r1_b2_authority import Authority, PLAN_ARTIFACT_DIGEST, PLAN_REPORT_SHA256, event_anchor

FUNCS={"read","require_key","session","encryption_probe","execute","worker","archive_results",
       "report_results"}
NO_KEYS=("CDEA_PROVIDER_SECRET","CDEA_LEDGER_TOKEN","RCA_TRACE_ARCHIVE_PASSPHRASE",
         "OPENAI_API_KEY","RCA_API_KEY","DASHSCOPE_API_KEY","GH_TOKEN","GITHUB_TOKEN")


def prepare(plan, out):
    from stage_r1_terminal import stage
    stage(plan,out,attestation=h.ATTESTATION)
    path=out/"route_cdea_authorized_live.py"
    tree=ast.parse(path.read_text())
    functions={n.name for n in tree.body if type(n) is ast.FunctionDef and n.name in FUNCS}
    h.require(functions==FUNCS)
    # Cut the old Contents-CAS CLI, all its side doors and its previous launch grant.
    tree.body=[n for n in tree.body if isinstance(n,(ast.Import,ast.ImportFrom,ast.Assign))
                  or (type(n) is ast.FunctionDef and n.name in FUNCS)]
    for node in tree.body:
        if isinstance(node,ast.ImportFrom) and node.module=="route_cdea_live_guard":
            node.names=[a for a in node.names if a.name not in ("GitHubCAS","Ledger")]
    path.write_text(ast.unparse(tree)+"\n")
    h.require("GitHubCAS" not in path.read_text() and "security_preflight" not in path.read_text()
              and "if __name__" not in path.read_text())


def marker(anchor):
    return dict(anchor, b1_artifact=PLAN_ARTIFACT_DIGEST,b1_report=PLAN_REPORT_SHA256,
                history_attestation=h.ATTESTATION,encryption_round_trip=True,prior_claim=False,
                provider_calls=0,authorization="guarded_first_R1_only")


def no_extra_secrets(mode):
    expected={"prepare":set(),"verify":{"CDEA_LEDGER_TOKEN"},
              "probe":{"RCA_TRACE_ARCHIVE_PASSPHRASE"},
              "live":{"CDEA_PROVIDER_SECRET","CDEA_LEDGER_TOKEN"},
              "archive":{"RCA_TRACE_ARCHIVE_PASSPHRASE"},"report":set()}[mode]
    h.require(set(k for k in NO_KEYS if os.environ.get(k))==expected)


class ScopedProvider:
    def __init__(self, upstream, authorities, shared, ledger, endpoint):
        self.client,self.authorities,self.shared,self.ledger=upstream,authorities,shared,ledger
        self.endpoint=endpoint

    def post(self,url,*,json):
        from route_cdea_live_guard import allow
        h.require(url==self.endpoint and url=="https://dashscope.aliyuncs.com/compatible-mode/v1/chat/completions")
        allow(json)
        # Last authorization check after reservation and immediately before dispatch.
        self.authorities.verify_launch(starting=False)
        self.authorities.verify_rule()
        _,_,prior,current=self.shared.snapshot()
        h.require(current is not None and current["identity"]==self.ledger.identity
                  and current["arms"] and current["arms"][-1]["state"]=="active"
                  and [r for r in current["rows"] if not r["settled"]]==[
                      dict(arm=len(current["arms"])-1,charge=h.MAXIMUM,settled=False)]
                  and prior+sum(r["charge"] for r in current["rows"])<=h.LIMIT)
        # This is the only provider network call; client has zero redirects/retries.
        return self.client.post(url,json=json)


def main():
    p=argparse.ArgumentParser()
    p.add_argument("mode",choices=("prepare","verify","probe","live","archive","report"))
    p.add_argument("--plan",type=Path,required=True)
    p.add_argument("--out",type=Path,required=True)
    args=p.parse_args()
    os.umask(0o077)
    no_extra_secrets(args.mode)
    anchor=event_anchor(os.environ)
    frozen=json.loads(args.plan.read_bytes())
    h.check_plan(frozen)
    out=args.out
    if args.mode=="prepare":
        prepare(frozen,out)
        return

    # Import only the generated allowlist; no legacy Contents writer is staged here.
    import route_cdea_authorized_live as app
    from native_main_experiment import ROOT, verify_plan
    import route_cdea_live_guard as guard
    import night_journal as journal
    from night_journal import SharedStore, NightLedger
    from r1_b2_wire import Port, LinearStore
    expected_stage=Path(os.environ["R1_STAGE"]).resolve()
    h.require(expected_stage==(Path(os.environ["RUNNER_TEMP"])/"r1-stage").resolve())
    h.require(all(Path(m.__file__).resolve().parent==expected_stage for m in (app,guard,journal)))
    h.require(verify_plan(ROOT,frozen)==frozen)
    app.freeze_identity(frozen)

    if args.mode=="probe":
        # This step never receives GitHub write or provider keys.
        passphrase=app.require_key("RCA_TRACE_ARCHIVE_PASSPHRASE")
        h.require(len(passphrase)>=16)
        out.mkdir(mode=0o700)
        app.encryption_probe(frozen,out,passphrase)
        (out/"encryption-proof").write_text(h.digest(anchor)+"\n")
        return
    if args.mode=="archive":
        return app.archive_results(frozen,out,app.require_key("RCA_TRACE_ARCHIVE_PASSPHRASE"))
    if args.mode=="report":
        return app.report_results(frozen,out,anchor)

    token=app.require_key("CDEA_LEDGER_TOKEN")
    with app.session(token,timeout=15) as github:
        auth=Authority(github,anchor)
        auth.verify_launch(starting=True)
        shared=SharedStore(LinearStore(Port(github,auth),auth),h.PREFIX)
        shared.ready()
        h.require((out/"encryption-proof").read_text()==h.digest(anchor)+"\n")
        if args.mode=="verify":
            with (out/"verified-preflight-receipt.json").open("x") as stream:
                json.dump(marker(anchor),stream,sort_keys=True)
            print(json.dumps(dict(anchor,preflight="verified",provider_calls=0,ledger_writes=0)))
            return
        h.require(app.read(out/"verified-preflight-receipt.json")==marker(anchor))
        # The existing guarded execute has its own exact, separately minimized marker.
        # This different exclusive file is created once after the immutable
        # richer receipt was validated. Neither is overwritten or created early.
        app.write(out/"verified-preflight.json",dict(anchor,encryption_round_trip=True,
                                                   prior_claim=False,provider_calls=0))
        key=app.require_key("CDEA_PROVIDER_SECRET")
        h.require(key!=token)
        with app.session(key,timeout=300) as provider:
            ledger=NightLedger(shared,frozen,limit=h.LIMIT,run=anchor["run_id"],attempt=1)
            app.execute(frozen,out,anchor,ledger,ScopedProvider(provider,auth,shared,ledger,app.ENDPOINT))


if __name__=="__main__":
    try:
        main()
    except Exception as exc:
        sys.exit("First R1 release failed closed: "+type(exc).__name__)
