"""Keep Xero source lines separate from document totals and journal postings."""

from migration import require
from preservation.manual import mapped
from preservation.reader import amount, day
from qbo_migration import dollars

COLUMNS = {
    "invoiceamountdue": "open", "billamountdue": "open", "billtotal": "total",
    "invoiceid": "documentId", "billid": "documentId", "contactid": "contactId",
    "lineitemid": "LineItemID", "description": "Description",
    "quantity": "Quantity", "unitamount": "UnitAmount", "lineamount": "LineAmount",
    "taxamount": "TaxAmount", "taxtype": "TaxType", "inventoryitemcode": "ItemCode",
    "itemcode": "ItemCode", "discount": "DiscountRate", "discountrate": "DiscountRate",
}
LINE_KEYS = {key for key in COLUMNS.values() if key[0].isupper()} | {"DiscountAmount"}


def check_extensions(group, doc, at):
    from preservation.line_evidence import extension

    values = []
    for row in group:
        calculated = extension(row.get("Quantity"), row.get("UnitAmount"), row.get("LineAmount"),
                               row.get("DiscountRate"), row.get("DiscountAmount"), row["_at"])
        values.append(calculated)
    if all(v is not None for v in values) and not any(r.get("LineAmount") for r in group):
        subtotal = sum(values)
        tax = sum(amount(r.get("TaxAmount", "")) for r in group)
        require(amount(doc.get("total", "")) in (subtotal, subtotal + tax),
                at + " quantity and unit price do not match the document total.")


def documents(rows, *, audit=False):
    """Combine rows only with positive line evidence and matching financial controls."""
    grouped = {}
    identities = {}
    for row in rows:
        require(row.get("party") and row.get("number"),
                row["_at"] + " needs a contact and document number on every line.")
        key = row["party"], row["number"]
        if uid := row.get("documentId"):
            require(identities.setdefault(uid, key) == key,
                    row["_at"] + " reuses a document ID with another contact or number.")
        grouped.setdefault(key, []).append(row)

    for (_, number), group in grouped.items():
        doc = dict(group[0])
        at = doc["_at"] + " · " + number
        require(len({r["_batch"] for r in group}) == 1,
                at + " appears in overlapping exports. Keep one complete copy.")
        for key, normalize in (("total", amount), ("open", amount), ("date", day),
                               ("due", day), ("status", str.casefold),
                               ("amountpaid", amount), ("amountcredited", amount), ("fullypaidondate", str),
                               ("documentId", str), ("contactId", str), ("docType", str.casefold)):
            values = {normalize(r[key]): r[key] for r in group if r.get(key)}
            require(len(values) <= 1, at + " has conflicting " + key + " values.")
            if values:
                doc[key] = next(iter(values.values()))
        if audit == 2:
            for key in ("totalTax", "subTotal"):
                supplied = {amount(r[key]) for r in group if r.get(key)}
                require(len(supplied) <= 1, at + " has conflicting " + key + " values.")
                if supplied:
                    doc[key] = dollars(supplied.pop())
            if doc.get("totalTax"):
                if any(r.get("TaxAmount") for r in group):
                    require(amount(doc["totalTax"]) == sum(amount(r.get("TaxAmount", "")) for r in group),
                            at + " tax total differs from the line taxes.")
                if doc.get("subTotal"):
                    require(amount(doc["subTotal"]) + amount(doc["totalTax"]) == amount(doc.get("total", "")),
                            at + " subtotal and tax disagree with the document total.")
        doc["_statuses"] = [s for r in group for s in r.get("_statuses", [])]
        if len(group) == 1 and not (LINE_KEYS & doc.keys()) and not (audit and doc.get("code")):
            yield doc
            continue

        if len(group) > 1:
            require(all(r.get("LineAmount") for r in group) or
                    all(r.get("LineItemID") for r in group),
                    at + " repeats a document. Include LineAmount or unique LineItemID on each line.")
        if audit == 2:
            check_extensions(group, doc, at)
            if doc.get("subTotal") and any(r.get("TaxAmount") for r in group):
                require(amount(doc["subTotal"]) + sum(amount(r.get("TaxAmount", "")) for r in group)
                        == amount(doc.get("total", "")), at + " subtotal differs from line taxes and total.")
        ids = [r["LineItemID"] for r in group if r.get("LineItemID")]
        require(len(ids) == len(set(ids)), at + " has duplicate line IDs.")
        if any(r.get("LineAmount") for r in group):
            require(all(r.get("LineAmount") for r in group), at + " is missing a line amount.")
            subtotal = sum(amount(r["LineAmount"]) for r in group)
            tax = sum(amount(r.get("TaxAmount", "")) for r in group)
            require(doc.get("total") and amount(doc["total"]) in (subtotal, subtotal + tax),
                    at + " line amounts do not match the document total. Check missing lines and tax.")
        doc["_lines"] = group
        doc.pop("_custom", None)
        yield doc


def fields(row, tenant):
    result = mapped(row["_custom"], tenant)
    tracking = {item["Name"]: item for item in row.get("_tracking", [])}
    for field in result:
        track = tracking.get(field["Name"], {})
        if track.get("TrackingCategoryID"):
            field["DefinitionId"] = track["TrackingCategoryID"]
        if track.get("TrackingOptionID"):
            field["TrackingOptionID"] = track["TrackingOptionID"]
    return result


def source_lines(rows, tenant):
    result = []
    for row in rows:
        item = {key: row[key] for key in sorted(LINE_KEYS) if row.get(key)}
        if row.get("code"):
            item["AccountCode"] = row["code"]
        for key in ("LineAmount", "TaxAmount"):
            if key in item:
                item[key] = dollars(amount(item[key]))
        if row.get("_tracking"):
            item["Tracking"] = row["_tracking"]
        if row.get("_custom"):
            item["CustomField"] = fields(row, tenant)
        result.append(item)
    return result


def working_lines(invoice, tenant):
    """Normalize file and connected tracking values for the existing line-field reader."""
    result = []
    for source in invoice.get("LineItems") or []:
        line = dict(source)
        fields = list(line.get("CustomField") or [])
        # Manual tracking is already represented in CustomField for the review inventory.
        if tenant.get("manualFields") not in (3, 4):
            for track in line.get("Tracking") or []:
                label = track.get("Name") or track.get("TrackingCategoryID")
                value = track.get("Option") or track.get("TrackingOptionID")
                if label and value:
                    field = dict(Name=str(label), StringValue=str(value), Type="StringType",
                                 OwnBookOrigin=dict(provider="Xero", company=tenant["tenantId"]))
                    if track.get("TrackingCategoryID"):
                        field["DefinitionId"] = track["TrackingCategoryID"]
                    fields.append(field)
        if fields:
            line["CustomField"] = fields
        result.append(line)
    return result


def display_items(lines, total):
    """Show original lines only if their amounts independently reproduce the posted total."""
    if not lines or any(r.get("LineAmount") in (None, "") for r in lines):
        return []
    try:
        items = [
            dict(description=r.get("Description") or r.get("ItemCode") or f"Line {i}",
                 amount=dollars(amount(r["LineAmount"])))
            for i, r in enumerate(lines, 1)
        ]
        subtotal = sum(amount(item["amount"]) for item in items)
        tax = sum(amount(r.get("TaxAmount") or "") for r in lines)
        if subtotal != amount(total):
            if subtotal + tax != amount(total):
                return []
            items.append(dict(description="Tax", amount=dollars(tax)))
        return items
    except ValueError:
        return []


def verify_accounts(doc, journal, chart, at, *, revised=False, summary=None):
    """Balance document allocations independently of the receivable/payable control."""
    from collections import Counter

    lines = doc.get("LineItems", [])
    coded = any(line.get("AccountCode") for line in lines)
    if not summary and not coded and not (revised and any(line.get("TaxAmount") for line in lines)):
        return
    sign = -1 if doc["Type"] == "ACCREC" else 1
    if doc.get("CreditType"):
        sign *= -1
    control = "DEBTORS" if doc["Type"] == "ACCREC" else "CREDITORS"
    posted = Counter()
    tax_codes = set()
    for entry in journal["JournalLines"]:
        account = chart[entry["AccountID"]]
        if account["SystemAccount"] != control:
            posted[account["Code"]] += sign * amount(entry["NetAmount"])
            if revised:
                from preservation.line_evidence import tax_account
                if tax_account(account):
                    tax_codes.add(account["Code"])
    reason = at + " line account allocation differs from the journal. Check codes, line amounts and tax."
    if summary:
        posted_tax = sum(posted[k] for k in tax_codes)
        if summary.get("totalTax"):
            require(abs(amount(summary["totalTax"])) == posted_tax, at + " tax posted differs from total tax.")
        if summary.get("subTotal"):
            require(abs(amount(summary["subTotal"])) + posted_tax == amount(doc["Total"]),
                    at + " subtotal differs from total and posted tax.")
        if any(r.get("TaxAmount") for r in lines):
            require(abs(sum(amount(r.get("TaxAmount","")) for r in lines)) == posted_tax,
                    at + " tax posted differs from line taxes.")
    if not coded:
        # Summary journals can include tax within one gross posting. When split,
        # verify the tax independently even without supplied line account codes.
        tax = sum(amount(r.get("TaxAmount", "")) for r in lines)
        if tax and (len(posted) > 1 or tax_codes):
            require(sum(posted[k] for k in tax_codes) == abs(tax), at + " has an unmatched tax posting.")
        return
    require(all(r.get("AccountCode") for r in lines), reason)
    if not all("LineAmount" in r for r in lines):
        if revised and (tax := sum(amount(r.get("TaxAmount", "")) for r in lines)):
            require(sum(posted[k] for k in tax_codes) == abs(tax), at + " has an unmatched tax posting.")
            for code in tax_codes:
                posted.pop(code)
        require({r["AccountCode"] for r in lines} == set(posted), reason)
        require(len(posted) == 1, at + " needs line amounts for multiple accounts.")
        return
    gross = sum(amount(r["LineAmount"]) for r in lines)
    inclusive = abs(gross) == amount(doc["Total"])
    direction = -1 if gross < 0 else 1
    expected = Counter()
    tax = 0
    for line in lines:
        part = direction * amount(line.get("TaxAmount", ""))
        expected[line["AccountCode"]] += direction * amount(line["LineAmount"]) - (part if inclusive else 0)
        tax += part
    # A separately posted tax amount must reconcile outside the supplied line accounts.
    require(all(posted[code] == value for code, value in expected.items()), reason)
    if revised and tax:
        require(all(code in tax_codes for code, value in posted.items() if code not in expected and value),
                at + " has tax posted outside a recognized tax account. Check the chart and journal.")
    others = [value for code, value in posted.items() if code not in expected and value]
    require(sum(others) == tax and all(value * tax > 0 for value in others), reason)
