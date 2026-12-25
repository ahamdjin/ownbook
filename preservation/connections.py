"""Typed references shared by manual documents, allocations and bank statements."""
from migration import require
from qbo_reports import token
from .financial_columns import DOCUMENTS, TRANSFERS, date_value
from .reference_fields import (
    BILL_REFERENCE, PARTIES, PAYMENT_DATES, PAYMENT_REFERENCES,
    PAYMENTS, TARGETS, XERO_DOCUMENT_KEYS, match_aliases, version,
)


def party_ids(kind, keys):
    """A contact ID can identify either role, but typed IDs stay on their own side."""
    for label, value in keys:
        if not value or label not in PARTIES or not label.endswith(" ID"):
            continue
        uid = str(value).strip()
        if label == "Contact ID" or kind == "Contact" or label == kind + " ID":
            yield "Contact ID", uid
            for role in (("Customer", "Vendor") if kind == "Contact" else (kind,)):
                if label in ("Contact ID", role + " ID"):
                    yield role + " ID", uid


def journal_number(value):
    """Xero journal references are numeric. Never apply this to external document IDs."""
    digits = value.strip().lstrip("#")
    if digits.isascii() and digits.isdigit() and len(digits) <= 12:
        return int(digits)
    return None


def reference_headings(labels, keys, *, xero, origin):
    """Read the same alternative headings as supporting reports, even without a primary number."""
    aliases = match_aliases(origin)
    refs = [aliases.get(token(label)) for label in labels]
    if xero:
        if "number" not in keys and "appliedTo" not in keys:
            for i, ref in enumerate(refs):
                if ref in TARGETS and ref.endswith(" number"):
                    keys[i] = "number"
                    break
    else:
        for i, ref in enumerate(refs):
            if ref in PAYMENT_REFERENCES:
                keys[i] = "payment"
            elif ref in TARGETS:
                keys[i] = ref.lower().replace(" ", "") if ref.endswith(" ID") else "target"
    return refs


def references(values, meta, *, xero_journal=False):
    refs = []
    aliases = match_aliases(meta)
    for key, value in values.items():
        label = aliases.get(key)
        if label not in PARTIES | PAYMENTS | TARGETS:
            continue
        if xero_journal:
            # Contact is already resolved by the Xero journal reader. Its native
            # InvoiceID and InvoiceNumber also describe purchase documents.
            if label == "Contact":
                continue
            if key in XERO_DOCUMENT_KEYS:
                label = "Document ID" if key == "invoiceid" else "Document number"
        elif version(meta) >= 3 and "tenantId" in meta and key in XERO_DOCUMENT_KEYS:
            label = "Document ID" if key == "invoiceid" else "Document number"
        refs.append((label, value))
    return refs


def check_dates(row, values, meta, at):
    for k in PAYMENT_DATES:
        if k in values:
            value = values[k]
            require(date_value(row.setdefault("date", value), meta, at) == date_value(value, meta, at),
                    at + " has conflicting payment dates.")


def resolve_documents(directory, key, refs):
    """Xero uses InvoiceID on purchases too. Resolve it only against the known side."""
    kind = "Bill" if directory.sides.get(key) == "Vendor" else "Invoice"
    return [(label.replace("Document", kind), value) for label, value in refs]


def check_journals(directory, batches):
    """Validate against the resolved transaction, including the actual split allocations."""
    for uid, rows in batches:
        for row in rows:
            for source in (row, row.get("_ledger", {})):
                if evidence := source.get("_references"):
                    at, refs = evidence
                    key = directory.transactions.get(uid)
                    resolved = resolve_documents(directory, key, refs)
                    require(key and directory.match(resolved, transaction=key) == key,
                            at + " has conflicting journal contact, payment or document references.")


def bind_product(kind, row, values, meta, at):
    """Use the supplemental matching vocabulary for catalog and document rows."""
    aliases = match_aliases(meta)
    refs = {}
    if row.get("ItemCode"):
        refs["SKU"] = row["ItemCode"]
    for column, value in values.items():
        label = aliases.get(column)
        if label in ("Product ID", "SKU"):
            require(refs.setdefault(label, value) == value, at + " has conflicting " + label + " columns.")
    if kind in DOCUMENTS:
        if refs:
            row["_product_refs"] = at, refs
        return
    keys = row.setdefault("_keys", [])
    for label, value in refs.items():
        field = "itemId" if label == "Product ID" else "sku"
        require(row.setdefault(field, value) == value, at + " has conflicting " + label + " columns.")
        if (label, value) not in keys:
            keys.append((label, value))


def check_products(groups):
    """Index the complete catalog after upload deduplication, independent of file order."""
    by_id, by_code = {}, {}
    for row in groups.get("Items") or groups.get("Item", []):
        at = row.get("_at") or f"{row['_title']} row {row['_row']}"
        if uid := row.get("itemId"):
            require(uid not in by_id, at + " reuses a product ID.")
            by_id[uid] = row
        if code := row.get("sku"):
            require(code not in by_code, at + " needs a unique item code.")
            by_code[code] = row
    for kind in sorted(DOCUMENTS):
        for row in groups.get(kind, []):
            if "_product_refs" not in row:
                continue
            at, refs = row["_product_refs"]
            product = None
            if (uid := refs.get("Product ID")) and by_id:
                require(uid in by_id, at + " references a missing product ID.")
                product = by_id[uid]
            if (code := refs.get("SKU")) and by_code:
                require(code in by_code, at + " references missing product code " + code + ".")
                require(product is None or product is by_code[code],
                        at + " has conflicting product ID and SKU.")
                product = by_code[code]
            if kind in ("Invoices", "Bills") and product and product.get("sku"):
                row["ItemCode"] = product["sku"]


def bind(kind, row, values, meta, at):
    if version(meta) >= 10 and (kind in ("Item", "Items") or kind in DOCUMENTS):
        bind_product(kind, row, values, meta, at)
    if version(meta) >= 2 and kind in ("Journal", "GeneralLedger"):
        refs = references(values, meta, xero_journal="tenantId" in meta)
        if version(meta) >= 3 and kind == "Journal" and "tenantId" not in meta:
            for column, label in (("appliedto", "Document number"), ("appliedtoref", "Document number"),
                                  ("targetid", "Document ID"), ("appliedtoid", "Document ID")):
                if column in values:
                    refs.append((label, values[column]))
        if refs:
            row["_references"] = (at, refs)
        check_dates(row, values, meta, at)
    if kind == "Journal" and "tenantId" in meta:
        for label, value in references(values, meta):
            if label in PAYMENTS:
                field = "_paymentReference" if label in PAYMENT_REFERENCES else "_paymentId"
                require(row.setdefault(field, value) == value, at + " has conflicting payment references.")
        return
    if kind not in DOCUMENTS | TRANSFERS | {"BankReconciliation"}:
        return
    refs = references(values, meta)
    if kind == "BankReconciliation":
        if version(meta) >= 2:
            check_dates(row, values, meta, at)
        row["_refs"] = refs
        return

    xero = "tenantId" in meta
    for label, value in refs:
        if label in PARTIES:
            if label.startswith(("Customer", "Vendor")):
                side = "Invoice" if label.startswith("Customer") else "Bill"
                expected = {"Invoices": "Invoice", "OpenInvoices": "Invoice",
                            "Bills": "Bill", "UnpaidBills": "Bill"}.get(kind, side)
                require(side == expected and row.setdefault("_targetKind", side) == side,
                        at + " has the wrong party type. Match customers to invoices and vendors to bills.")
            if label.endswith(" ID"):
                key = "contactId" if xero else label.lower().replace(" ", "")
                if key == "contactid":
                    key = "_genericContactId"
            else:
                key = "party" if xero else "name"
            require(row.setdefault(key, value) == value, at + " has conflicting contact references.")
        if label in TARGETS or label in ("Document ID", "Document number"):
            side = label.split()[0]
            if kind in TRANSFERS:
                if side != "Document":
                    require(row.setdefault("_targetKind", side) == side,
                            at + " has a conflicting bill or invoice target type.")
                key = ("targetId" if xero else "targetid") if label.endswith(" ID") else (
                    "appliedTo" if xero else "target")
                require(row.setdefault(key, value) == value, at + " has conflicting payment targets.")
            else:
                # Xero exports can use InvoiceNumber and InvoiceID on purchase bills.
                expected = "Bill" if kind in {"Bills", "UnpaidBills"} else "Invoice"
                require(side in (expected, "Document") if version(meta) >= 3 else
                        side != "Bill" or expected == "Bill", at + " has conflicting document references.")
                key = ("documentId" if xero else label.lower().replace(" ", "")) if label.endswith(" ID") else (
                    "number" if xero else "target")
                require(row.setdefault(key, value) == value, at + " has conflicting document references.")
        if kind in TRANSFERS:
            if label in ("Bill payment ID", BILL_REFERENCE) and version(meta) >= 3:
                require(row.setdefault("_targetKind", "Bill") == "Bill",
                        at + " has a conflicting bill or invoice target type.")
            if label in PAYMENT_REFERENCES:
                key = "_paymentReference" if xero else "payment"
                require(row.setdefault(key, value) == value, at + " has conflicting payment references.")
            if xero and label in ("Payment ID", "Bill payment ID"):
                require(row.setdefault("_paymentId", value) == value, at + " has conflicting payment IDs.")
    if kind in TRANSFERS:
        check_dates(row, values, meta, at)


def payment_source(payment, rows, used):
    """Retain Xero export IDs separately from generated journal identities."""
    for row in rows:
        at = row["_at"]
        require(row.get("_paymentReference", payment["Reference"]) == payment["Reference"],
                at + " has conflicting payment references.")
        if uid := row.get("_paymentId"):
            require(payment.setdefault("SourcePaymentID", uid) == uid and
                    used.setdefault(uid, payment["PaymentID"]) == payment["PaymentID"],
                    at + " has conflicting payment IDs.")


def check_bank(rows, directory):
    for row in rows:
        refs = row.get("_refs")
        if not refs:
            continue
        key = directory.transactions.get(row["_transaction"])
        refs = resolve_documents(directory, key, refs)
        require(key and directory.match(refs, transaction=key) == key,
                row["_at"] + " has conflicting bank contact, payment or document references.")
