# Admission rival probe (new development data only)

This is a Pod admission micro-experiment, **not** an end-to-end RCA run.
It tests what a real API server exposes for competing mechanisms without
changing the archived agent, historical captures, or scoring.

Use only an isolated disposable lab cluster with Kubernetes >= 1.30,
ResourceQuota and ServiceAccount admission enabled, and Pod scheduling
gates supported. Record the actual server build and admission configuration.
Do not execute on production or on historical experiment namespaces.

## Audit preparation

In the lab API server's existing audit policy, add a rule before broader
matching rules for the exact new test namespace (example: rca-rival-trial01).
Do not replace the cluster's existing policy. Check the server's audit log
configuration and retention separately; this tool does not configure it.

```yaml
- level: RequestResponse
  namespaces: ["rca-rival-trial01"]
  verbs: ["create"]
  resources:
  - group: ""
    resources: ["pods"]
  omitStages: ["RequestReceived"]
- level: Metadata
  namespaces: ["rca-rival-trial01"]
  verbs: ["create", "update", "patch", "delete", "deletecollection"]
  resources:
  - group: ""
    resources: ["resourcequotas", "resourcequotas/status", "serviceaccounts", "pods", "pods/status"]
```

Only the controlled probe namespace should receive this body-level rule.
Audit logs can contain sensitive information. Keep the raw logs local and
restrict access. Export the relevant completed events as JSON Lines; do not
upload unrelated cluster logs. The metadata rule is supplementary; it does
not establish admission-time completeness or exclude unobserved writes.

## Run

From research/rca_evidence/runtime, review the plan first (no API calls):

```sh
python run_admission_probe.py probe --case E7 --run-id trial01 --context lab --out ./new-probes/trial01
```

Only after verifying the dedicated lab context and audit policy, opt in:

```sh
python run_admission_probe.py probe --case E7 --run-id trial01 --context lab --out ./new-probes/trial01 --execute
python run_admission_probe.py associate --out ./new-probes/trial01 --audit ./scoped-audit.jsonl
```

Use a different opaque run ID and empty output directory for each case.
E0 is the no-fault control; E1/E2/E3/E4 inject pods/CPU/memory/account
respectively; E5/E6/E7 combine pods with CPU/memory/account.
All cases use the same Pod request shape. Quota readiness is checked before
the live request. The script creates a fresh namespace; existing namespaces
cause failure. A successful Pod has a scheduling gate and disables automatic
ServiceAccount token mounting. Check cluster admission mutation policies
and do not assume the gate survives arbitrary third-party admission changes.

There is no application-level retry of the Pod POST. The audit association
fails if multiple exact matching audit identities are present. A transport
failure or partial capture is not evidence of a quota failure. Preserve
failed runs and use a new run ID rather than overwriting results.

The script never deletes namespaces. After collecting records and checking
the exact namespace and UID, the lab operator must clean up the resources.

## Evidence boundaries

- design.json is injection truth, for the evaluator only. Do not expose it
  or the case label through the agent's registered tools.
- server-version.json identifies the observed server version, not its
  effective plugin order or configuration.
- before.json and after.json are independent snapshots, not an atomic
  admission-time state.
- pod-request.json is the submitted object, not the post-mutation object.
- transport.json records only kubectl exit status.
- association.json requires exact request body, namespace and a unique
  completed audit identity, plus bracket and checksum checks. Its
  qualification remains provisional_only.

Neither the experiment design nor a rejected request's first error can
certify all rival exclusions. Even a successful live create cannot be reused
as proof about a different failed attempt. No current output certifies X.

To qualify admission-time evidence, capture from the actual version-matched
server code path: plugin execution/skip/error status, effective Pod inputs,
applicable quota identity and resourceVersion, evaluated hard/used/delta,
and ServiceAccount lookup identity/result. Bind records to a verified
request identity and source, and preserve missing/skipped checks as unknown.
This requires a real instrumented lab run and comparison against an
unmodified control; it is not implemented by this probe.
