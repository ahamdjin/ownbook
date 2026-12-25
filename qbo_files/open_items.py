"""Cross-check closing receivables/payables without creating or allocating transactions."""

from collections import defaultdict

from migration import cents, require
from qbo_reports import token

from .identities import label as normalized
from .identities import party_names
from preservation.reader import amount, day

REPORTS = {
    "OpenInvoices": ("Open Invoices", "Invoice", "Customer"),
    "UnpaidBills": ("Unpaid Bills", "Bill", "Vendor"),
}


def check(groups, entities, end, *, manual=False, establish=False, source=None):
    from .normalize import total, where

    checks = {}
    for report, (title, kind, party_type) in REPORTS.items():
        if report not in groups:
            continue
        outstanding = {}
        refs = defaultdict(list)
        unnumbered = defaultdict(list)
        for uid, obj in entities[kind].items():
            require(
                "Balance" in obj,
                f"Check {kind} {uid} in QuickBooks. No balance was supplied.",
            )
            balance = cents(str(obj["Balance"]))
            require(balance >= 0, f"Review the negative balance on {kind} {uid}.")
            if not balance:
                continue
            party = entities[party_type][obj[party_type + "Ref"]["value"]][
                "DisplayName"
            ]
            aliases = party_names(entities, uid, kind, party)
            outstanding[uid] = (obj, aliases, balance)
            reference = normalized(str(obj.get("DocNumber") or ""))
            if reference:
                refs[reference].append(uid)
            else:
                for alias in aliases:
                    unnumbered[alias, obj["TxnDate"]].append(uid)
        seen = set()
        parents = []
        for row in groups[report]:
            if total(row):
                if parents:
                    parents.pop()
                continue
            if not any(
                row.get(k)
                for k in (
                    "date",
                    "type",
                    "id",
                    "ref",
                    "target",
                    "balance",
                    "amount",
                    "due",
                )
            ):
                if not row.get("_group0"):
                    parents.clear()
                parents.append(row["_label"])
                continue
            at = where(row)
            require(
                token(row.get("type", kind)) == token(kind),
                at
                + " includes a credit or another transaction type. Check it in the connected import.",
            )
            require("balance" in row, at + " needs an Open Balance column.")
            revised = (source or {}).get("manualAudit") == 2
            ref = row.get("ref") or row.get("target", "")
            if revised:
                require(not row.get("target") or normalized(row["target"]) == normalized(ref),
                        at + " has conflicting document numbers.")
                supplied_ids = {row[k] for k in ("id", "invoiceid", "billid", "targetid") if row.get(k)}
                require(len(supplied_ids) <= 1 and not row.get("billid" if kind == "Invoice" else "invoiceid"),
                        at + " has conflicting document IDs.")
            party = normalized(row.get("name") or row.get("_group0") or ":".join(parents))
            candidates = []
            if revised and supplied_ids:
                candidates = list(supplied_ids)
            elif row.get("id"):
                candidates = [row["id"]]
            elif ref:
                candidates = refs[normalized(ref)]
            elif party and row.get("date"):
                # A missing reference is common on bills. Never break ties by amount.
                candidates = unnumbered[party, day(row["date"])]
            matches = []
            for uid in candidates:
                if uid not in outstanding:
                    continue
                doc, contacts, expected = outstanding[uid]
                if ref and normalized(str(doc.get("DocNumber") or "")) != normalized(
                    ref
                ):
                    continue
                if party and party not in contacts:
                    continue
                if row.get("date") and day(row["date"]) != doc["TxnDate"]:
                    continue
                if establish and row.get("amount") and amount(row["amount"]) != cents(doc["TotalAmt"]):
                    continue
                matches.append(uid)
            require(
                len(matches) == 1,
                at
                + " needs a unique open "
                + kind.lower()
                + " with matching number, date and contact. Check report dates and payment matches.",
            )
            uid = matches[0]
            require(uid not in seen, at + " repeats an open document.")
            seen.add(uid)
            doc, _, expected = outstanding[uid]
            if revised:
                from .normalize import check_party_id
                person = entities[party_type][doc[party_type + "Ref"]["value"]]
                check_party_id(row, party_type, person, at, source or {})
            if source and source.get("manualFields") == 4 and row.get("_custom"):
                from preservation.manual import mapped
                existing = {f["Name"].casefold(): f["StringValue"] for f in doc.get("CustomField", [])}
                for field in mapped(row["_custom"], source):
                    name = field["Name"].casefold()
                    require(name not in existing or existing[name] == field["StringValue"],
                            at + " conflicts with the Journal field " + field["Name"])
                    if name not in existing:
                        doc.setdefault("CustomField", []).append(field)
            if establish:
                from qbo_migration import dollars
                value = amount(row["balance"])
                require(0 < value <= expected, at + " has an impossible open amount.")
                doc["Balance"] = dollars(value)
                expected = value
            require(
                doc["TxnDate"] <= end and amount(row["balance"]) == expected,
                at
                + " has a different balance for "
                + (ref or uid)
                + ". Check the payment matches.",
            )
            if (source or {}).get("importChecks") == 2:
                from preservation.integrity import settlement
                gross = cents(doc["TotalAmt"])
                paid = credited = None
                if source.get("manualAudit"):
                    from preservation.integrity import chronology
                    chronology(row, doc["TxnDate"], end, at)
                    if source["manualAudit"] == 2:
                        from preservation.line_evidence import quickbooks_line
                        quickbooks_line(dict(row, amount=row.get("amount") or doc["TotalAmt"]), at, summary=True)
                        if source.get("evidenceVersion"):
                            tax = doc.get("ReportTaxCents", 0)
                            for key in ("totaltax","taxtotal"):
                                if row.get(key):
                                    require(amount(row[key]) == tax, at + " tax differs from the tax account posting.")
                            if row.get("subtotal"):
                                require(amount(row["subtotal"]) + tax == gross, at + " subtotal differs from journal.")
                        if row.get("taxamount"):
                            require(amount(row["taxamount"]) == doc.get("ReportTaxCents"),
                                    at + " tax differs from the tax account posting.")
                    if row.get("amount"):
                        require(amount(row["amount"]) == gross, at + " amount differs from the journal total.")
                    if not doc.get("ReportSettlement"):
                        paid, credited = gross - expected, 0
                    else:
                        credit_kind = "CreditMemo" if kind == "Invoice" else "VendorCredit"
                        if not any(c.get(party_type + "Ref") == doc.get(party_type + "Ref")
                                   for c in entities.get(credit_kind, {}).values()):
                            paid, credited = gross - expected, 0
                settlement(row, gross, expected, at, paid=paid, credited=credited)
            if row.get("due"):
                due = day(row["due"])
                require(
                    not doc.get("DueDate") or due == doc["DueDate"],
                    at + " has a different due date for " + (ref or uid) + ".",
                )
                if manual:
                    doc["DueDate"] = due
        missing = outstanding.keys() - seen
        if establish:
            for uid in missing:
                outstanding[uid][0]["Balance"] = "0.00"
            closing = sum(cents(obj["Balance"]) for obj in entities[kind].values())
            totals = [amount(r["balance"]) for r in groups[report]
                      if r["_label"].lower() in ("total", "grand total") and total(r) and "balance" in r]
            require(totals == [closing], title + " needs a matching grand total. Export the full report.")
        elif missing:
            uid = min(missing)
            raise ValueError(
                f"{title} is missing {outstanding[uid][0].get('DocNumber') or uid}. Export the full report through {end}."
            )
        require(
            seen
            or any(
                total(row) and "balance" in row and amount(row["balance"]) == 0
                for row in groups[report]
            ),
            f"{title} has no checkable balances.",
        )
        checks[report] = {
            "count": len(seen),
            "cents": sum(cents(v[0]["Balance"]) for v in outstanding.values()),
        }
    return checks
