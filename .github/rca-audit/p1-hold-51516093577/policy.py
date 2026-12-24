"""Exact single new-run receipt scope. No provider, no old artifact selector, no caller supplied policy."""
from receipt_gate import ArtifactBinding,ReceiptBinding
REPO='Tdypositive/Cloud-OpsBench'
BRANCH='research/rca-evidence-validation-2026-12-14'
ACTOR=150166460
REPOSITORY_ID=1476935458
INSTALL_BASE='b574cf785073923cd3ac1aa53752c78f29bd4ba8'
INSTALL_BASE_ROOT='42076af5f163364dd5373b6bf4101b5203bf96b0'
TERMINAL_ROOT='7c0599b96a2608bca74f6bf522949e1ed6b9b882'
STAGE_PATHS=tuple('research/rca_evidence/accounting/'+n for n in ('branch_execution.py','branch_failure_stage.py','branch_guard.py','branch_ledger.py','branch_live_release.py','test_branch_failure_stage.py'))
TERMINAL='37cb6ce7a6608c1f24a9a4f8fec2e086175b76ab'
TERMINAL_JOURNAL='96702db3866eec5d6ac80bfb1cfe6c6f03fd1ddf'
TERMINAL_ACTIVATION='f1de7cc6e6bc3f2d02f61627005631cdfbab14b8'
LIVE_MARKER='d71f7ac9a201e8468f6f667b7bebc5c6fdfd7592'
FREE_MARKER='d5f868e4cbb5905aebf0bb0adece116e35f80b18'
PLAN_BLOB='55d8925518da753ef62e5d92010caeb1e1b7f6b5'
APPROVAL_BLOB='6e35876b4861f1228ac512f1eeefabc60f202e96'
REGISTRY_BLOB='000db284da53c8033a10cb1f27c7db8eb4bcdfc0'
HOME='.github/rca-accounting/v2/validation'
AUDIT='.github/rca-audit/p1-hold-51516093577'
WORKFLOW='.github/workflows/rca-p1-current-hold-receipt-audit.yml'
REQUEST=AUDIT+'/request.json'
INSTALL_PATHS=(WORKFLOW,AUDIT+'/policy.py',AUDIT+'/receipt_gate.py',AUDIT+'/child.py',AUDIT+'/entry.py')
MODE='read-only-current-p1-hold-receipt-v1'
ARTIFACT=ArtifactBinding(REPO,BRANCH,51516093577,'dc2857a92f1bea736d3b4300d8d5a088e0dca4bd',1,17740446466,'branch-v2-encrypted-51516093577','a7d30e50084ef30442a38ab654540170f79b72ddb07bf74a27d1390219ab1d9d',35546)
RECEIPT=ReceiptBinding(BRANCH,'f44cf1c2e9bf63b3d37635047a78d3d3e40605c37855aae991d98be92e0b843a','51516093577',3,'a0093d317edf71c639b76921ee12e55938ce2c1784e7556c88246b6d76593419',TERMINAL,'71ac4ff9e86d3fd0a9864a5200503fcefea5f61d23aa23d39788477dde5bb1d8',('58fb5b788dca95a89bdcc2f6c66b205da19e600128703d5e9b5b263e5a9db46b','f82982aed5aeb1a4dc549587401afbffd69c2f084cb80001670c9928ee64ba47','2244a8facaedfee8fe6ed4ba0d8c8bcd5b0e4b6265dd4f49f88c99ac4cfe8001'))
# Fixed synthetic self-test uses different identities and a synthetic-only key. No actual artifact paths.
FIXTURE=ReceiptBinding(BRANCH,'a'*64,'999999',3,'b'*64,'c'*40,'d'*64,('1'*64,'2'*64,'3'*64))
FIXTURE_DEBIT=321
FIXTURE_RECEIPT={'branch':BRANCH,'reservation_commit':FIXTURE.reservation_commit,'opening':FIXTURE.opening,'confirmed':{'kind':'settle','run':FIXTURE.run,'plan':FIXTURE.plan,'index':FIXTURE.index,'request':FIXTURE.request,'debit':FIXTURE_DEBIT,'receipt':'4'*64}}
# Filled from exact independently frozen local candidate bytes before any install.
SOURCE_SHA={'entry.py': '3f748af56917db4be9e4b5a8c7767b31331ce1ee21ad2b4e1bc89747c04543f2', 'child.py': 'e06572646d0e5fd8267cd397e0c588ad8cc615bd32218d9c8587a2b3e24cfc27', 'receipt_gate.py': 'e925a8befe2c4a454332486fe4326ac99ad4f3cc050f13cf7abfb1fc79785a81'}
