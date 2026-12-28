# Inventory evidence source availability and ASRS abstention

At frozen source 016f911, the exposed startup/55 cache and raw Kubernetes
capture contain three Secret inventory variants, all blank strings (plain,
wide, labels). No named Secret read was recorded. The native GetResources
adapter maps both empty and absent namespace-scoped list returns to the same
"No resources found in ... namespace." text. That response cannot independently
prove absence, let alone absence at a historical image-pull attempt. Existing
ASRS startup rules are therefore not relaxed. An extra automatic inventory
read with the same unverified semantics is not claimed to fix this refusal.

The new offline audit compares plain recorded inventory, original capture,
and actual native return for Secret, ServiceAccount and ResourceQuota across
the Boutique cases. It exports counts and per-case statuses only; it does
not expose Secret names, data, raw returns or labels. No runtime component
imports the offline audit. A populated table is an observation, not proof of
complete inventory or a causal relationship. No negative conclusion follows
from absent, blank, header-only, malformed or fallback responses.

The purpose is to distinguish source availability limitations from missing
planner actions before adding new causal validation rules. Startup/55 remains
an exposed diagnostic example, not an implementation special case. This audit
does not establish whether its correct terminal draft is independently sufficient;
that requires blinded evidence adjudication. Performance aggregate alerts also
lack independently established causal linkage; additional source audit needed.
