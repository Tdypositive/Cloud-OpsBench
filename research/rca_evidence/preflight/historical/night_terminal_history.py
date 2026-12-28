"""Close one verified *historical* interrupted batch without editing its rows.

This is a narrow admission rule for a later, explicitly reviewed plan,
not a new billing window, reset, retry, or permission to dispatch. The
attestation identifies exact immutable GitHub Actions artifacts and the
entire cumulative ledger prefix, not merely a failure-status string.
"""
from hashlib import sha256
import json

FAILED_PLAN="6a51d2fb91d2f0de93189cb6dd002025ec4d93d53a09b2559f707adac0262f94"
FAILED_RUN="49178416259"
FAILED_PAIR=("boutique/admission/12","native_cdea_asrs")
HISTORY="6527c89e1b4234f36953e9243c6662493e4b60d1be343cd5775931ffded84224"
BATCH_CHARGE=236984
PRIOR_TOTAL=1292841
TOTAL=1529825
N=26
CAP=30_000_000
STATUS="execution_transport_failure"
COMPLETED_SEAL="854b848a5ef8afc46c146f281585b7033cf6acf054d6fa638cf6b41ad1ac531b"
INTERRUPTED_SEAL="3999667eadbb54c7d282da7facf0b684b8196dfdd44edb2747d284fe170953be"


def digest(obj):
    return sha256(json.dumps(obj,sort_keys=True,separators=(",",":"),ensure_ascii=False).encode()).hexdigest()


def known_closed_terminal(batch, history, requested_plan):
    """True only for one pre-audited, fully settled, immutable failure prefix."""
    a=batch["identity"]
    if (requested_plan==FAILED_PLAN or a["plan"]!=FAILED_PLAN or a["run"]!=FAILED_RUN
            or a["attempt"]!=1 or a["limit"]!=CAP or a["expected_arms"]!=4
            or len(history)!=4 or history[-1]!=batch or digest(history)!=HISTORY):
        return False
    arms=batch["arms"]
    rows=batch["rows"]
    if (len(arms)!=4 or [x["state"] for x in arms]!=["complete","complete","complete",STATUS]
            or tuple(arms[-1]["pair"])!=FAILED_PAIR or len(rows)!=N
            or any(r["settled"] is not True or type(r["charge"]) is not int or r["charge"]<=0
                   or type(r["arm"]) is not int or not 0<=r["arm"]<len(arms) for r in rows)):
        return False
    return (sum(r["charge"] for r in rows)==BATCH_CHARGE
            and sum(r["charge"] for b in history for r in b["rows"])==TOTAL
            and [sum(r["arm"]==i for r in rows) for i in range(4)]==[7,5,7,7])


def distinct_retry_scope(plan, pairs):
    return plan!=FAILED_PLAN and FAILED_PAIR not in pairs


def amend_verified_source(text):
    """Adapt the existing staged guard and reject any unexpected source seam."""
    replacements=[
        ("from route_cdea_live_guard import Denied, Ledger, PLAN, RESERVE, digest",
         "from route_cdea_live_guard import Denied, Ledger, PLAN, RESERVE, digest\n"
         "from night_terminal_history import known_closed_terminal, distinct_retry_scope"),
        ("    batches = document[\"batches\"]",
         "    if not distinct_retry_scope(plan, ()):\n"
         "        raise Denied(\"Do not retry the interrupted plan\")\n"
         "    batches = document[\"batches\"]"),
        ('                    len(arms) != who["expected_arms"] or any(a["state"] != "complete" for a in arms))):',
         '                    len(arms) != who["expected_arms"] or (any(a["state"] != "complete" for a in arms)\n'
         '                    and not known_closed_terminal(batch, batches[:i+1], plan)))):'),
        ('        self.identity["expected_arms"] = len(self.order)',
         '        if not distinct_retry_scope(PLAN,self.order):\n'
         '            raise Denied("Do not retry the interrupted arm")\n'
         '        self.identity["expected_arms"] = len(self.order)'),
    ]
    for old,new in replacements:
        if text.count(old)!=1:
            raise ValueError("Unexpected append-only journal guard source")
        text=text.replace(old,new)
    return text
