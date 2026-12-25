"""Translate XeroTrust exports into the existing journal-v1 and document contract.

Original JSONL is always retained. Journal net amounts are in base currency.
A verified activity import is not an independently matched trial balance.
"""

from collections import Counter, defaultdict
import csv
from datetime import datetime
from decimal import Decimal
import io
import json
import re

from capture import verified_files
from connectors import XERO
from migration import FIELDS, cents, require
from qbo_migration import ROLES, dollars

ACCOUNT_TYPES = {
    "BANK": "Bank",
    "CURRENT": "Other Current Asset",
    "INVENTORY": "Other Current Asset",
    "PREPAYMENT": "Other Current Asset",
    "FIXED": "Fixed Asset",
    "NONCURRENT": "Other Asset",
    "CURRLIAB": "Other Current Liability",
    "LIABILITY": "Other Current Liability",
    "TERMLIAB": "Long Term Liability",
    "EQUITY": "Equity",
    "REVENUE": "Income",
    "SALES": "Income",
    "OTHERINCOME": "Other Income",
    "DIRECTCOSTS": "Cost of Goods Sold",
    "EXPENSE": "Expense",
    "OVERHEADS": "Expense",
    "DEPRECIATN": "Expense",
}
SYSTEM_TYPES = {"DEBTORS": "Accounts Receivable", "CREDITORS": "Accounts Payable"}
INVOICES = {"ACCREC": "Invoice", "ACCPAY": "Bill"}
PAYMENTS = {"ACCRECPAYMENT": "Payment", "ACCPAYPAYMENT": "BillPayment"}
JOURNAL = re.compile(r"journals(?:-\d{4}(?:-\d{2}){0,2})?\.jsonl")


def account_type(row):
    return SYSTEM_TYPES.get(row.get("SystemAccount")) or ACCOUNT_TYPES.get(
        row.get("Type")
    )


def available(files):
    files = set(files)
    return {"accounts.jsonl", "organisations.jsonl", "tenant.json"} <= files and any(
        JOURNAL.fullmatch(path) for path in files
    )


def amount(value):
    # Do not round sub-cent postings or accept NaNs.
    v = Decimal(str(value))
    if v.is_zero():
        return 0
    require(
        v.is_finite() and -3 <= v.adjusted() < 13 and v * 100 == int(v * 100),
        "Xero amount requires review",
    )
    return cents(format(v, ".2f"))


def day(value):
    return datetime.fromisoformat(value).date().isoformat()


def indexed(rows, field):
    result = {}
    for row in rows:
        uid = row[field]
        require(
            isinstance(uid, str) and uid.strip() == uid and uid and uid not in result,
            "Missing or repeated Xero " + field,
        )
        result[uid] = row
    return result


def translate(db, key):
    files = dict(verified_files(db, key, XERO))
    require(available(files), "Xero organisation, account and journal exports required")

    def rows(path):
        return [
            json.loads(s, parse_float=str) for s in files.get(path, b"").splitlines()
        ]

    tenant = json.loads(files["tenant.json"])
    require(not tenant.get("failedCategories") and not tenant.get("incompleteRecords"),
            "Xero data is incomplete. Review the failed categories before importing.")
    (org,) = rows("organisations.jsonl")
    require(
        tenant["tenantId"] and org["OrganisationID"] == tenant["tenantId"],
        "Xero organisation does not match this tenant",
    )
    require(org["BaseCurrency"] == "USD", "Only USD Xero books can be converted")
    accounts = indexed(rows("accounts.jsonl"), "AccountID")
    contacts = indexed(rows("contacts.jsonl"), "ContactID")
    invoices = indexed(rows("invoices.jsonl"), "InvoiceID")
    payments = indexed(rows("payments.jsonl"), "PaymentID")
    journals = indexed(
        (r for f in sorted(files) if JOURNAL.fullmatch(f) for r in rows(f)), "JournalID"
    )
    require(journals, "Empty Xero journal export")
    originals = defaultdict(dict)
    names, roles, codes = {}, {}, {}
    for uid, row in accounts.items():
        name = row["Name"].strip()
        kind = account_type(row)
        require(
            name and name.casefold() not in {v.casefold() for v in names.values()},
            "Duplicate or empty Xero account name",
        )
        names[uid] = name
        if kind:
            roles[name] = ROLES[kind]
        if row.get("Code"):
            require(row["Code"] not in codes, "Duplicate Xero account code")
            codes[row["Code"]] = uid
        originals["Account"][uid] = dict(
            Id=uid, Name=name, AccountType=kind, Active=row.get("Status") != "ARCHIVED"
        )

        if row.get("CustomField"):
            originals["Account"][uid]["CustomField"] = row["CustomField"]

    def party(uid, role):
        c = contacts.get(uid)
        require(c and c.get("Name", "").strip(), "Missing Xero document contact")
        addr = next(
            (a for a in c.get("Addresses", []) if a.get("AddressType") == "STREET"), next(iter(c.get("Addresses") or []), {})
        )
        originals[role][uid] = dict(
            Id=uid,
            DisplayName=c["Name"].strip(),
            PrimaryEmailAddr={"Address": c.get("EmailAddress")},
            BillAddr=dict(
                Line1=addr.get("AddressLine1"),
                Line2=addr.get("AddressLine2"),
                Line3=addr.get("AddressLine3"), Line4=addr.get("AddressLine4"),
                CountrySubDivisionCode=addr.get("Region"),
                City=addr.get("City"),
                PostalCode=addr.get("PostalCode"),
                Country=addr.get("Country"),
            ),
            Active=c.get("ContactStatus") != "ARCHIVED",
        )
        if number := next((p["PhoneNumber"] for p in c.get("Phones", []) if p.get("PhoneNumber")), None):
            originals[role][uid]["PrimaryPhone"] = {"FreeFormNumber": number}
        if c.get("CustomField"):
            originals[role][uid]["CustomField"] = c["CustomField"]
        return c["Name"].strip()

    for uid, c in contacts.items():
        if tenant.get("manualAudit") and not c.get("IsCustomer") and not c.get("IsSupplier"):
            party(uid, "Contact")
        for flag, role in (("IsCustomer", "Customer"), ("IsSupplier", "Vendor")):
            if c.get(flag):
                party(uid, role)
    for uid, row in indexed(rows("items.jsonl"), "ItemID").items():
        sales = row.get("SalesDetails") or {}
        originals["Item"][uid] = dict(
            Id=uid,
            Name=row.get("Name") or row.get("Code"),
            Type="Inventory" if row.get("IsTrackedAsInventory") else "NonInventory",
            Active=row.get("IsSold", True),
            Description=row.get("Description"),
            IncomeAccountRef={"value": codes.get(sales.get("AccountCode"))},
            UnitPrice=sales.get("UnitPrice"),
            Sku=row.get("Code", ""), Taxable=sales.get("Taxable", False), SalesTaxCode=sales.get("TaxType"),
        )
        if row.get("CustomField"):
            originals["Item"][uid]["CustomField"] = row["CustomField"]

    docs, expected, credit_groups = {}, {}, {}
    enhanced = tenant.get("profile") == "xero-files-v1" and tenant.get("importChecks")
    from xero_files.document_lines import working_lines
    for uid, inv in invoices.items():
        if inv["Status"] in ("DRAFT", "SUBMITTED", "VOIDED", "DELETED"):
            continue
        require(
            inv["Status"] in ("AUTHORISED", "PAID")
            and inv["Type"] in INVOICES
            and inv["CurrencyCode"] == "USD",
            "Review Xero invoice currency, type or status",
        )
        kind = INVOICES[inv["Type"]]
        customer = kind == "Invoice"
        credit = enhanced and inv.get("CreditType")
        if credit:
            kind = "CreditMemo" if customer else "VendorCredit"
        who = inv["Contact"]["ContactID"]
        reference = (inv.get("InvoiceNumber") or inv.get("Reference") or uid).strip()
        docs[uid] = dict(
            kind=kind,
            reference=reference,
            party_id=who,
            party=party(who, "Customer" if customer else "Vendor"),
            amount=dollars(amount(inv["Total"])),
            balance=dollars(amount(inv["AmountDue"])),
        )
        if credit:
            docs[uid]["unapplied"] = docs[uid].pop("balance")
            docs[uid]["creditType"] = credit
            for i, link in enumerate(inv.get("Allocations", [])):
                target = link["InvoiceID"]
                require(target in invoices and link["Date"] >= max(day(inv["Date"]), day(invoices[target]["Date"])),
                        "Credit application predates a document. Include the application date.")
                credit_groups[f"allocation-{uid}-{i}"] = dict(
                    day=link["Date"], party=who, cash="0.00",
                    kind="Payment" if customer else "BillPayment",
                    charges={target: link["Amount"]}, credits={uid: link["Amount"]})
        expected[uid] = inv["Type"]
        source_lines = working_lines(inv, tenant)
        originals[kind][uid] = dict(
            Id=uid,
            DocNumber=reference,
            TxnDate=day(inv["Date"]),
            DueDate=day(inv["DueDate"]),
            PrivateNote=credit or inv.get("Reference"),
            **({"Line": source_lines, "TotalAmt": inv["Total"]} if source_lines else {}),
            **({"ReportFieldLines": inv["ReportFieldLines"]} if inv.get("ReportFieldLines") else {}),
            **({"SourceInvoiceID": inv["SourceInvoiceID"]} if inv.get("SourceInvoiceID") else {}),
            **({"CustomField": inv["CustomField"]} if inv.get("CustomField") else {}),
        )
    for uid, pay in payments.items():
        if pay["Status"] == "DELETED":
            continue
        parts = pay.get("Allocations") if enhanced else None
        target = parts[0]["InvoiceID"] if parts else (pay.get("Invoice") or {}).get("InvoiceID")
        require(
            pay["Status"] == "AUTHORISED" and target in docs and uid not in docs,
            "Unmatched Xero payment or unsupported allocation",
        )
        d = docs[target]
        typ = expected[target] + "PAYMENT"
        require(pay.get("PaymentType", typ) == typ, "Xero payment type mismatch")
        expected[uid] = typ
        reference = (pay.get("Reference") or uid).strip()
        value = dollars(amount(pay["Amount"]))
        docs[uid] = dict(
            kind=PAYMENTS[typ],
            reference=reference,
            party_id=d["party_id"],
            party=d["party"],
            amount=value,
            unapplied="0.00",
            applied=[dict(target=link["InvoiceID"], reference=docs[link["InvoiceID"]]["reference"],
                          amount=link["Amount"]) for link in parts] if parts else
                    [dict(target=target, reference=d["reference"], amount=value)],
        )
        originals[PAYMENTS[typ]][uid] = dict(
            Id=uid, TxnDate=day(pay["Date"]), PaymentRefNum=reference,
            **({"SourcePaymentID": pay["SourcePaymentID"]} if pay.get("SourcePaymentID") else {})
        )

    for uid, doc in invoices.items():
        if doc.get("SourceAttachments"):
            originals[docs[uid]["kind"] if uid in docs else INVOICES[doc["Type"]]][uid]["SourceAttachments"] = doc["SourceAttachments"]
    for uid, pay in payments.items():
        if pay.get("SourceAttachments"):
            originals[PAYMENTS[pay["PaymentType"]]][uid]["SourceAttachments"] = pay["SourceAttachments"]
        if pay.get("ReportFieldLines"):
            originals[PAYMENTS[pay["PaymentType"]]][uid]["ReportFieldLines"] = pay["ReportFieldLines"]
    lines = io.StringIO(newline="")
    writer = csv.writer(lines, lineterminator="\n")
    writer.writerow(FIELDS)
    dates, used, numbers = [], set(), set()
    movement = Counter()
    count = 0
    for jid, entry in journals.items():
        number = entry["JournalNumber"]
        require(
            type(number) is int and number > 0 and number not in numbers,
            "Invalid or duplicate Xero journal number",
        )
        numbers.add(number)
        date = day(entry["JournalDate"])
        dates.append(date)
        source = entry.get("SourceID")
        typ = entry.get("SourceType")
        related = typ in INVOICES or typ in PAYMENTS
        if related:
            require(
                source in expected and expected[source] == typ,
                "Missing Xero invoice or payment for journal",
            )
        uid = source if related else jid
        require(
            uid not in used and (related or uid not in docs),
            "Xero journal revision requires review",
        )
        used.add(uid)
        d = docs.get(uid)
        kind = d["kind"] if d else "JournalEntry"
        ref = d["reference"] if d else (entry.get("Reference") or str(number)).strip()
        if d:
            require(
                originals[kind][uid]["TxnDate"] == date,
                "Xero journal date differs from document",
            )
        else:
            originals[kind][uid] = dict(
                Id=uid, DocNumber=ref, TxnDate=date, PrivateNote=typ
            )
        if enhanced == 2:
            from preservation.integrity import describe
            raw = originals[kind][uid]
            if note := describe(l.get("Description") for l in entry["JournalLines"]):
                raw["PrivateNote"] = note
            if entry.get("Counterparty"):
                role, cid = entry["Counterparty"]
                party(cid, role)
                raw[role + "Ref"] = {"value": cid}
            if entry.get("Prepayment"):
                raw["PrivateNote"] = note or "Prepayment " + ref
                advance = entry.get("AdvanceDocument", {})
                for field in ("CustomField", "ReportFieldLines", "SourceAttachments"):
                    if field in advance:
                        raw[field] = advance[field]
            for key_name in ("RevisionOf", "Prepayment", "BankEvidence", "CashSource"):
                if key_name in entry:
                    raw[key_name] = entry[key_name]
        if entry.get("SourceAttachments"):
            originals[kind][uid]["SourceAttachments"] = entry["SourceAttachments"]
        if entry.get("ReportFieldLines"):
            originals[kind][uid]["ReportFieldLines"] = entry["ReportFieldLines"]
        if any(line.get("CustomField") for line in entry["JournalLines"]):
            originals[kind][uid]["JournalFieldLines"] = entry["JournalLines"]
        control = Counter()
        before = count
        for line in entry["JournalLines"]:
            value = amount(line["NetAmount"])
            if not value:
                continue
            account = names.get(line["AccountID"])
            require(account in roles, "Unmapped Xero journal account")
            if roles[account] in ("RECEIVABLE", "PAYABLE"):
                control[roles[account]] += value
            movement[account] += value
            writer.writerow(
                [
                    uid,
                    date,
                    kind,
                    ref,
                    d["party"] if d else "",
                    line.get("Description") or typ or "",
                    account,
                    dollars(max(value, 0)),
                    dollars(max(-value, 0)),
                ]
            )
            count += 1
        require(count - before >= 2, "Incomplete Xero journal")
        if d:
            role = "RECEIVABLE" if kind in ("Invoice", "Payment", "CreditMemo") else "PAYABLE"
            sign = 1 if kind in ("Invoice", "BillPayment", "VendorCredit") else -1
            require(
                dict(control) == {role: sign * cents(d["amount"])},
                "Xero control line differs from document",
            )
        else:
            require(
                not control or (enhanced == 2 and entry.get("RevisionOf") in docs), "Unallocated Xero receivable or payable requires review"
            )
    require(docs.keys() <= used, "Xero documents missing from journals")
    require(
        len(numbers) == max(numbers),
        "Xero journal history has gaps. Export the complete history.",
    )
    controls = {
        "company": org["Name"],
        "currency": "USD",
        "from": min(dates),
        "through": tenant["fileReview"]["closingDate"] if enhanced == 2 else max(dates),
        "transactions": len(used),
        "lines": count,
        "movement": {k: dollars(v) for k, v in movement.items()},
        "documents": docs,
        "xero": {"capture": key, "roles": {name: roles[name] for name in movement}},
    }
    if credit_groups or any("creditType" in d for d in docs.values()):
        controls["creditGroups"] = credit_groups
    from xero_files import validate
    if validate(files, tenant, accounts, movement, controls):
        controls["xero"]["trialVerified"] = True
    if enhanced == 2:
        from preservation.integrity import working_details
        working_details(controls, originals)
        if tenant.get("manualAudit"):
            controls["manualAudit"] = tenant["manualAudit"]
            if tenant.get("evidenceVersion"):
                controls["evidenceVersion"] = tenant["evidenceVersion"]
    originals["_forms"] = []
    return (
        lines.getvalue().encode(),
        json.dumps(controls, sort_keys=True).encode(),
        dict(originals),
    )
