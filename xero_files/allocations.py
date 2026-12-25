"""Match only explicit allocations. Never spread a balance by invoice age or amount."""
from collections import defaultdict

from migration import require
from preservation.reader import amount, day
from qbo_migration import dollars, token

CREDIT_TYPES = {
    "creditnote": "Credit note", "credit": "Credit note",
    "prepayment": "Prepayment", "overpayment": "Overpayment",
}
CREDIT_SOURCES = {
    prefix + suffix: (side, label)
    for side, prefixes in (("ACCREC", ("receivable", "accrec", "sales", "receive")),
                           ("ACCPAY", ("payable", "accpay", "purchase", "spend")))
    for prefix in prefixes for suffix, label in CREDIT_TYPES.items()
}


def allocations(groups):
    from preservation.connections import journal_number
    result = defaultdict(list)
    for row in groups.get("Allocations", []):
        key = journal_number(row.get("jid", ""))
        require(key is not None,
                row["_at"] + " needs a numeric Journal ID.")
        require(row.get("appliedTo") and amount(row.get("allocated", "")) > 0,
                row["_at"] + " needs a target and a positive amount applied.")
        result[key].append(row)
    return result


def match(num, side, party, docs, rows, value, date):
    """A split must resolve to distinct documents of the same side and party."""
    links = []
    seen = set()
    for row in rows:
        expected = "Invoice" if side == "ACCREC" else "Bill"
        require(row.get("_targetKind",expected) == expected, f"Journal {num} has a conflicting bill target type.")
        require(row.get("_paymentTotal",value) == value, f"Journal {num} has a conflicting payment amount.")
        ref = row["appliedTo"]
        target = docs.get((side, party, ref))
        require(target and not target.get("CreditType") and row.get("party", party) == party,
                f"Journal {num} needs a matching invoice or bill by contact and document number. Check {ref}.")
        require(not row.get("targetId") or row["targetId"] == target.get("SourceInvoiceID"),
                f"Journal {num} has a conflicting allocation target ID. Check {ref}.")
        require(not row.get("number") or row["number"] == ref,
                f"Journal {num} has conflicting allocation references. Check {ref}.")
        require(ref not in seen, f"Journal {num} repeats an allocation to {ref}.")
        seen.add(ref)
        part = amount(row["allocated"])
        require(part > 0, f"Journal {num} needs positive allocations.")
        links.append(dict(InvoiceID=target["InvoiceID"], Amount=dollars(part),
                          Date=day(row["date"]) if row.get("date") else date))
    require(sum(amount(a["Amount"]) for a in links) == value,
            f"Journal {num} allocations must add up to {dollars(value)}.")
    return links


def payment(num, typ, party, date, rows, lines, chart, docs, supplied):
    side = typ.removesuffix("PAYMENT")
    system = "DEBTORS" if side == "ACCREC" else "CREDITORS"
    parts, refs, bank_refs = [], set(), set()
    total = 0
    for row, line in zip(rows, lines):
        if row.get("ref"):
            refs.add(row["ref"])
        if chart[line["AccountID"]]["SystemAccount"] != system:
            if row.get("ref"):
                bank_refs.add(row["ref"])
            continue
        value = amount(line["NetAmount"]) * (-1 if side == "ACCREC" else 1)
        require(value > 0, f"Journal {num} has an invalid payment direction.")
        total += value
        ref = row.get("appliedTo") or row.get("number") or row.get("ref")
        if ref:
            parts.append(dict(appliedTo=ref, allocated=dollars(value)))
    require(total > 0 and party, f"Journal {num} needs a contact and a control account.")
    direct = {r["appliedTo"] for r in rows if r.get("appliedTo")}
    numbers = {r["number"] for r in rows if r.get("number")}
    require(not direct or not numbers or direct == numbers,
            f"Journal {num} has conflicting payment targets.")
    for row in rows:
        expected = "Invoice" if side == "ACCREC" else "Bill"
        require(row.get("_targetKind", expected) == expected, f"Journal {num} has a conflicting bill target type.")
        if row.get("targetId"):
            ref = row.get("appliedTo") or row.get("number") or row.get("ref")
            require(docs.get((side, party, ref), {}).get("SourceInvoiceID") == row["targetId"],
                    f"Journal {num} has a conflicting allocation target ID.")
    if supplied:
        # Independent detail can disambiguate a bank reference, never override an explicit target.
        explicit = direct or numbers
        if any(r.get("_strict") for r in supplied):
            targets = {r["appliedTo"] for r in supplied}
            for row in rows:
                ref = row.get("appliedTo") or row.get("number") or row.get("ref")
                if row.get("targetId") or (side, party, ref) in docs:
                    require(ref in targets, f"Journal {num} has conflicting allocation targets.")
        require(not explicit or explicit == {r["appliedTo"] for r in supplied},
                f"Journal {num} has conflicting payment targets.")
        if len(parts) > 1 and len({p["appliedTo"] for p in parts}) > 1:
            require(sorted((r["appliedTo"], amount(r["allocated"])) for r in supplied)
                    == sorted((p["appliedTo"], amount(p["allocated"])) for p in parts),
                    f"Journal {num} allocation amounts conflict with the journal.")
        parts = supplied
    elif len(direct or numbers or refs) == 1:
        parts = [dict(appliedTo=next(iter(direct or numbers or refs)), allocated=dollars(total))]
    if not supplied and (direct or numbers):
        require({r["appliedTo"] for r in parts} == (direct or numbers),
                f"Journal {num} needs one target per control line. Check Applied To.")
    require(parts, f"Journal {num} needs an allocation file with Journal ID, Applied To and Amount Applied.")
    links = match(num, side, party, docs, parts, total, date)
    require(all(a["Date"] == date for a in links), f"Journal {num} has a different payment date.")
    ref = next(iter(bank_refs or refs)) if len(bank_refs or refs) == 1 else f"Payment {num}"
    return dict(PaymentID="p" + str(num), PaymentType=typ, Status="AUTHORISED",
                Date=date, Reference=ref, Amount=dollars(total), Allocations=links)


def credit(num, side, label, party, ref, date, docs, rows, lines, chart, supplied, contact):
    system = "DEBTORS" if side == "ACCREC" else "CREDITORS"
    total = sum(amount(line["NetAmount"]) for line in lines
                if chart[line["AccountID"]]["SystemAccount"] == system)
    total *= -1 if side == "ACCREC" else 1
    require(party and ref, f"Journal {num} needs a contact and credit reference.")
    key = side, party, ref
    doc = docs.get(key)
    require(total > 0, f"Journal {num} needs a matching {system.lower()} credit posting.")
    targets = {r["appliedTo"] for r in rows if r.get("appliedTo")}
    if not doc:
        # Explicit journal and allocation amounts are sufficient for an on-account credit.
        who = contact(rows[0] | {"party": party})
        who["IsCustomer" if side == "ACCREC" else "IsSupplier"] = True
        used = sum(amount(r["allocated"]) for r in supplied) if supplied else (total if targets else 0)
        doc = docs[key] = dict(InvoiceID="c" + str(num), InvoiceNumber=ref, Type=side,
            Contact=dict(ContactID=who["ContactID"]), CurrencyCode="USD", Status="AUTHORISED",
            Date=date, DueDate=date, Total=dollars(total), AmountDue=dollars(total - used),
            CreditType=label)
    require(0 <= amount(doc["AmountDue"]) <= total, f"Journal {num} applies more than the available credit.")
    require(doc.get("CreditType") in (label, "Credit") and amount(doc["Total"]) == total,
            f"Journal {num} conflicts with the credit type or amount for {ref}.")
    doc["CreditType"] = label
    applied = total - amount(doc["AmountDue"])
    if targets and supplied:
        require(targets == {r["appliedTo"] for r in supplied},
                f"Journal {num} has conflicting credit targets.")
    if not supplied and len(targets) == 1:
        supplied = [dict(appliedTo=next(iter(targets)), allocated=dollars(applied))]
    require(supplied or not (applied or targets),
            f"Journal {num} needs credit allocations. Add Journal ID, Applied To and Amount Applied.")
    doc["Allocations"] = match(num, side, party, docs, supplied, applied, date)
    return doc["InvoiceID"]


def advance(num, side, party, ref, date, rows, lines, chart, docs, contact, supplied):
    """A balance-sheet advance is not an AP/AR credit. Keep its actual bank posting."""
    from xero_migration import account_type
    from qbo_migration import ROLES
    from preservation.integrity import prepayment

    require(party and ref, f"Journal {num} needs a prepayment contact and reference.")
    doc = docs.get((side, party, ref))
    require(not supplied and not any(r.get("appliedTo") for r in rows),
            f"Journal {num} needs separate transfer postings to apply this prepayment.")
    postings = [(ROLES[account_type(chart[l["AccountID"]])], chart[l["AccountID"]]["Name"],
                 amount(l["NetAmount"])) for l in lines]
    proof = prepayment(postings, side == "ACCPAY", ref)
    if doc:
        require(doc.get("CreditType") == "Prepayment" and doc["Date"] == date and
                doc["Total"] == doc["AmountDue"] == proof["remaining"] and not doc.get("BankAdvance"),
                f"Prepayment {ref} has a conflicting date, amount or application.")
        doc["BankAdvance"] = True
    who = contact(rows[0] | {"party": party})
    who["IsSupplier" if side == "ACCPAY" else "IsCustomer"] = True
    return dict(Counterparty=["Vendor" if side == "ACCPAY" else "Customer", who["ContactID"]],
                Prepayment=proof, **({"AdvanceDocument": doc} if doc else {}))
