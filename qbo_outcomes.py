"""Explain the fate of each captured QBO transaction without inferring missing postings."""

import json
import re
from collections import Counter
from datetime import date

from migration import require
from qbo_reports import token


VOID_TYPES = {"Invoice", "Payment", "BillPayment", "SalesReceipt"}


def zero(value):
    return bool(re.fullmatch(r"-?0+(?:\.0+)?", str(value)))


def no_activity(value):
    if isinstance(value, list):
        return all(no_activity(v) for v in value)
    if isinstance(value, dict):
        for k, v in value.items():
            if k == "LinkedTxn" and v:
                return False
            if k in (
                "Qty",
                "Quantity",
                "Balance",
                "HomeBalance",
                "TotalTax",
                "RemainingCredit",
                "Deposit",
                "UnappliedAmt",
            ) or k.endswith(("Amount", "Amt")):
                if not zero(v):
                    return False
            if not no_activity(v):
                return False
    return True


def void_candidate(kind, obj):
    if kind not in VOID_TYPES:
        return False
    statuses = {
        str(obj.get(k, "")).strip().lower() for k in ("TxnStatus", "status", "Status")
    }
    if "deleted" in statuses:
        return False
    status = bool(statuses & {"voided", "void"})
    prefix = re.match(r"^Voided\b", str(obj.get("PrivateNote", "")), re.I)
    if not status and not (prefix and zero(obj.get("TotalAmt"))):
        return False
    # A note alone proves nothing. Require all source amounts to be zero,
    # including any lines and balances, and no outgoing allocation links.
    field = {"Invoice": "Balance", "Payment": "UnappliedAmt"}.get(kind)
    require(
        zero(obj.get("TotalAmt"))
        and (not field or zero(obj.get(field)))
        and no_activity(obj),
        f"Review voided {kind} {obj['Id']}. Check amounts, quantities and links.",
    )
    return True


def exclude_voids(entities, txns, candidates, nonposting, types):
    """Filter the conversion view only. The original files remain immutable."""
    from source_forms import links

    for uid, day, kind in nonposting:
        if uid in candidates:
            require(
                candidates[uid] == dict(kind=types.get(token(kind)), date=day),
                "Voided record conflicts with report ID " + uid,
            )
    for other, (_, obj) in txns.items():
        for kind, uid in links(obj):
            if uid in candidates:
                require(
                    types.get(token(kind), kind) != candidates[uid]["kind"],
                    f"Transaction {other} still links to voided record {uid}",
                )
    for uid, row in candidates.items():
        del entities[row["kind"]][uid]
    return candidates


def transaction_index(files, controls, postings, *, include_posted=True):
    """Reconcile every core entity row with a dated posting or explicit exception."""
    from qbo_migration import TXNS, filename
    from source_categories import label

    posted = set(postings)
    voided = controls["qbo"].get("voided", {})
    groups = controls.get("creditGroups", {})
    movements = controls["qbo"].get("inventory", {}).get("movements", {})
    counts = Counter()
    records = []
    for kind in (*TXNS, "InventoryAdjustment"):
        path = filename(kind)
        for position, raw in enumerate(files.get(path, b"").splitlines(), 1):
            obj = json.loads(raw)
            uid = str(obj.get("Id", ""))
            day = obj.get("TxnDate")
            ident = (uid, kind, day if isinstance(day, str) else "")
            if ident in posted:
                posted.remove(ident)
                outcome = "posted"
            elif kind == "InventoryAdjustment":
                outcome = "linkedOnly"
            elif date.fromisoformat(day).isoformat() > controls["through"]:
                outcome = "afterCutoff"
            elif date.fromisoformat(day).isoformat() < controls["from"]:
                outcome = "beforeStart"
            elif voided.get(uid) == dict(kind=kind, date=day):
                outcome = "voided"
            elif (
                uid in groups
                and groups[uid]["kind"] == kind
                and zero(obj.get("TotalAmt"))
            ):
                outcome = "creditApplied"
            else:
                raise ValueError(f"No verified outcome for {kind} {uid}")
            counts[outcome] += 1
            if include_posted or outcome != "posted":
                records.append(
                    dict(
                        kind=kind,
                        label=label(kind),
                        file=path,
                        record=position,
                        id=uid,
                        date=day,
                        reference=str(
                            obj.get("DocNumber") or obj.get("PaymentRefNum") or ""
                        ),
                        outcome=outcome,
                    )
                )
    for uid, row in {**movements, **controls["qbo"].get("taxPayments", {})}.items():
        if row["reportOnly"]:
            ident = (uid, row["kind"], row["date"])
            require(ident in posted, "Report-only posting missing from ledger")
            posted.remove(ident)
            counts["reportOnly"] += 1
            records.append(
                dict(
                    id=uid,
                    kind=row["kind"],
                    label="Sales tax payment" if row["kind"] == "SalesTaxPayment" else "Opening inventory",
                    date=row["date"],
                    reference=row["reference"],
                    outcome="reportOnly",
                )
            )
    require(
        not posted
        and counts["posted"] + counts["reportOnly"] == controls["transactions"],
        "Posting count differs from the verified transaction list",
    )
    return dict(counts=dict(counts), records=records)
