"""Verify amounts settled by contact when reports omit individual payment links."""

from collections import Counter

from credit_groups import CREDIT
from migration import cents, require
from qbo_migration import dollars
from .open_items import REPORTS, check


def close_reports(groups, entities, end, net, roles):
    for report, (_, charge, side) in REPORTS.items():
        payment = "Payment" if side == "Customer" else "BillPayment"
        credit = CREDIT[payment]
        payments, credits = entities[payment], entities[credit]
        if not credits and (not payments or report not in groups):
            continue
        if any(p.get("Line") for p in payments.values()):
            require(not credits, "Use the full open balance reports without a payment CSV for credits.")
            continue
        require(report in groups, "Add the full " + REPORTS[report][0] + " report to check credits.")
        checks = check({report: groups[report]}, entities, end, manual=True, establish=True)
        customer = side == "Customer"
        role = "RECEIVABLE" if customer else "PAYABLE"
        control = sum(v for k, v in net.items() if roles[k] == role)
        require(control == checks[report]["cents"] * (1 if customer else -1),
                REPORTS[report][0] + " does not match the control account. Check dates and unapplied credits.")
        difference = Counter()
        for kind in (charge, payment, credit):
            for doc in entities[kind].values():
                n = cents(doc["TotalAmt"])
                if kind == charge:
                    n -= cents(doc["Balance"])
                if n:
                    difference[doc[side + "Ref"]["value"]] += n if kind == charge else -n
                    if kind == credit:
                        doc.pop("Balance", None)
                    doc["ReportSettlement"] = dict(amount=dollars(n), through=end, report=report)
        for uid, value in difference.items():
            require(not value, "Payments and credits do not reconcile for " +
                    entities[side][uid]["DisplayName"] + ". Check the full " + REPORTS[report][0] + " report.")


def decorate(acts):
    """Keep the statement cutoff distinct from transaction dates and explicit links."""
    from collections import defaultdict

    groups = defaultdict(list)
    for act in acts:
        if act["imported"] and (closing := act["detail"].get("reportSettlement")):
            value = cents(closing["amount"])
            report = closing["report"]
            allowed = {
                "OpenInvoices": ("Invoice", "Receipt", "CreditMemo"),
                "UnpaidBills": ("Bill", "Payment", "VendorCredit"),
            }
            require(act["contact"] and act["kind"] in allowed.get(report, ())
                    and 0 < value <= act["balance"] and act["day"] <= closing["through"],
                    "Invalid imported settlement")
            act["balance"] -= value
            groups[report, closing["through"], act["contact"]].append((act, value))
    for (report, end, _), rows in groups.items():
        charges, offsets = [], []
        for act, value in rows:
            side = charges if act["kind"] in ("Invoice", "Bill") else offsets
            side.append(dict(id=act["id"], num=act["num"], kind=act["kind"], amount=value))
        require(sum(r["amount"] for r in charges) == sum(r["amount"] for r in offsets),
                "Imported settlement no longer balances by contact.")
        # Only expose the other side when the reports force a unique split.
        unique = min(len(charges), len(offsets)) == 1
        for act, value in rows:
            other = offsets if act["kind"] in ("Invoice", "Bill") else charges
            act["links"].append(dict(
                num=report, day=end, amount=value, label="Settled by report date",
                members=other if unique else [], reportOnly=True,
            ))
