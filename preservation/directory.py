"""Manual directory evidence shared by capture and working-book checks."""
import re
from collections import Counter
from decimal import Decimal
from pathlib import PurePosixPath

from migration import require
from qbo_reports import token


def taxable(value, at):
    flag = token(value)
    if flag in {"salestax", "yes", "y", "true", "1", "tax", "taxable", "output", "output2"}:
        return True
    if flag in {"nosalestax", "no", "n", "false", "0", "none", "nontaxable", "nontax", "notax",
                "exempt", "zero", "zerorated", "zeroratedincome", "zeroratedsales"}:
        return False
    match = re.search(r"(\d+(?:\.\d+)?)\s*%", value)
    require(match, at + " needs a clear sales tax setting. Check the tax code or supply a percentage.")
    return Decimal(match[1]) > 0


def contact_details(groups):
    """A contact list is authoritative. Only fill missing details from unambiguous documents."""
    names, ids, details = {}, {}, {}
    authoritative = set()
    for kind in ("Contacts", "Invoices", "Bills", "Journal", "Allocations"):
        for row in groups.get(kind, []):
            party = row.get("party")
            if not party:
                continue
            at = row["_at"]
            uid = row.get("contactId")
            if uid:
                require(names.setdefault(party, uid) == uid and ids.setdefault(uid, party) == party,
                        at + " has a conflicting contact ID. Check contacts with the same name or ID.")
            if kind in ("Journal", "Allocations"):
                continue
            fields = details.setdefault(party, {})
            for key in CONTACT_FIELDS | {"email": "email"}:
                value = row.get(key)
                if value and (party, key) not in authoritative:
                    require(fields.setdefault(key, value) == value,
                            at + " has conflicting contact details. Include the current Contacts list.")
                    if kind == "Contacts":
                        authoritative.add((party, key))
    return details, names


CONTACT_FIELDS = {
    "phone": "phone", "phonenumber": "phone", "mobile": "mobile",
    "mobilenumber": "mobile", "poaddressline1": "poaddressline1", "poaddressline2": "poaddressline2",
    "poaddressline3": "poaddressline3", "poaddressline4": "poaddressline4",
    "pocity": "pocity", "poregion": "poregion", "popostalcode": "popostalcode", "pocountry": "pocountry",
    "saaddressline1": "saaddressline1", "saaddressline2": "saaddressline2",
    "saaddressline3": "saaddressline3", "saaddressline4": "saaddressline4",
    "sacity": "sacity", "saregion": "saregion", "sapostalcode": "sapostalcode", "sacountry": "sacountry",
}


def enrich_contact(c, fields):
    if fields.get("email"):
        c["EmailAddress"] = fields["email"]
    if number := fields.get("phone") or fields.get("mobile"):
        c["Phones"] = [dict(PhoneType="DEFAULT", PhoneNumber=number)]
    addresses = []
    for prefix, kind in (("sa", "STREET"), ("po", "POBOX")):
        addr = {key: fields[prefix + key.lower()] for key in (
            "AddressLine1", "AddressLine2", "AddressLine3", "AddressLine4", "City",
            "Region", "PostalCode", "Country") if fields.get(prefix + key.lower())}
        if addr:
            addresses.append(dict(AddressType=kind, **addr))
    if addresses:
        c["Addresses"] = addresses


def verify_custom(raw, record, uid):
    """Compare original field IDs, labels, literal text and default PDF visibility."""
    expected = Counter((str(v.get("DefinitionId", "")), v["Name"], v["StringValue"])
                       for v in raw.get("CustomField", []) if v.get("StringValue") not in (None, ""))
    if expected:
        actual = Counter((v["definition"], v["label"], v["value"])
                         for v in record.get("custom", {}).values() if v["print"] is False)
        require(expected == actual, "Reopened custom fields differ for " + uid)


def verify_report_rows(raw, detail, uid):
    """A balanced journal cannot detect detached or altered supplemental data."""
    files = Counter((f["source"], f["sheet"], PurePosixPath(f["file"]).name)
                    for f in raw.get("SourceAttachments", []) if "upload" in f)
    restored_files = Counter((f["source"], f["sheet"], f["name"])
                             for f in detail.get("sourceFiles", []) if "source" in f)
    require(files == restored_files, "Reopened attachments differ for " + uid)
    expected = raw.get("ReportFieldLines", [])
    actual = detail.get("reportRows", [])
    require(len(actual) == len(expected), "Reopened report row count differs for " + uid)
    for source, restored in zip(expected, actual):
        require(all(restored.get(key) == source[key] for key in ("file", "row", "rowId", "source", "sheet")),
                "Reopened report row identity differs for " + uid)
        fields = restored.get("fields", {})
        require(len(fields) == len(source["CustomField"]), "Reopened report columns differ for " + uid)
        verify_custom(source, {"custom": fields}, uid)
    require(raw.get("SourcePaymentID") == detail.get("sourcePaymentId"),
            "Reopened source payment ID differs for " + uid)


def verify_reopened(state, controls, originals, rows):
    """Reconcile each journal account and document relationship before issuing a receipt."""
    from migration import cents

    directory = {(r["kind"], r["source_id"]): r for r in state["sourceDirectory"]}
    accounts = {a["id"]: a["name"] for a in state["accounts"]}
    acts = {a["num"]: a for a in state["acts"]}
    expected, actual = Counter(), Counter()
    for r in rows:
        expected[r[1], r[7]] += r[8] - r[9]
    for uid, act in acts.items():
        for line in act["lines"]:
            actual[uid, accounts[line["account"]]] += line["value"]
    require(actual == expected and set(actual) == set(expected),
            "The reopened journal has different account allocations.")
    for uid, act in acts.items():
        raw = originals.get(act["detail"].get("sourceEntity"), {}).get(uid, {})
        verify_custom(raw, act["detail"], uid)
        verify_report_rows(raw, act["detail"], uid)
    for uid, doc in controls["documents"].items():
        kind = doc["kind"]
        role = "Customer" if kind in ("Invoice", "Payment", "CreditMemo") else "Vendor"
        act = acts[uid]
        party = directory.get((role, doc["party_id"]))
        require(party and party["local_id"] and act["contact"] == party["local_id"],
                "Reopened contact link differs for " + uid)
        raw = originals.get(kind, {}).get(uid, {})
        if controls.get("manualAudit") == 2 and kind in ("Invoice", "Bill", "CreditMemo", "VendorCredit"):
            require(act["detail"].get("sourceEntity") == kind and
                    act["detail"].get("sourceInvoiceId") == (raw.get("SourceInvoiceID") or uid),
                    "Reopened source document ID differs for " + uid)
        if kind in ("Invoice", "Bill"):
            require(act["due"] == raw.get("DueDate"), "Reopened due date differs for " + uid)
            if raw.get("Line"):
                lines = [{k:v for k,v in line.items() if k != "OwnBookFields"}
                         for line in act["detail"].get("sourceLines", [])]
                require(lines == raw["Line"], "Reopened source lines differ for " + uid)
                if controls.get("manualAudit") == 2 and "xero" in controls:
                    from xero_files.document_lines import display_items
                    if display_items(lines, raw["TotalAmt"]):
                        items = act["detail"].get("items", [])
                        for index, line in enumerate(lines):
                            if source_id := line.get("SourceItemID"):
                                product = directory.get(("Item", source_id))
                                require(product and index < len(items)
                                        and items[index].get("product") == product["local_id"],
                                        "Reopened product link differs for " + uid)
        if kind in ("Payment", "BillPayment") and doc.get("applied") and uid not in controls.get("creditGroups", {}):
            links = sorted((a["num"], a["amount"]) for a in act["links"] if not a.get("reportOnly"))
            require(links == sorted((a["target"], cents(a["amount"])) for a in doc["applied"]),
                    "Reopened payment allocations differ for " + uid)

    labels = product_labels(originals.get("Item", {})) if controls.get("manualAudit") == 2 else {}
    people = {p["id"]:p for p in state["contacts"]}
    products = {p["id"]:p for p in state["products"]}
    chart = {a["id"]: a for a in state["accounts"]}
    for kind in ("Customer", "Vendor", "Contact", "Item", "Account"):
        for uid, raw in originals.get(kind, {}).items():
            link = directory.get((kind, uid))
            require(link, "Missing directory entry for " + kind + " " + uid)
            if controls.get("evidenceVersion"):
                require(link["active"] == int(raw.get("Active") is not False),
                        "Reopened active status differs for " + uid)
            key = link["local_id"]
            if kind == "Account":
                if key is not None:
                    verify_custom(raw, chart[key], uid)
                continue
            if kind == "Item":
                if key is None:
                    if controls.get("manualAudit") == 2 and raw.get("Active") is not False and raw.get("Type") in (
                            "Service", "NonInventory"):
                        source_account = (raw.get("IncomeAccountRef") or {}).get("value")
                        account_id = directory.get(("Account", source_account), {}).get("local_id")
                        require(chart.get(account_id, {}).get("role") != "OPERATING_REVENUE",
                                "An eligible product was not restored. Review " + (raw.get("Name") or uid))
                    require(link["note"], "Missing product disposition for " + uid)
                    continue
                product = products.get(key)
                verify_custom(raw, product or {}, uid)
                account = (raw.get("IncomeAccountRef") or {}).get("value")
                require(product and product["account"] == directory["Account", account]["local_id"]
                        and product["name"] == (labels.get(uid) or raw.get("FullyQualifiedName") or raw["Name"]).strip()
                        and product.get("sku", "") == (raw.get("Sku") or "")
                        and product["description"] == (raw.get("Description") or "").strip()
                        and Decimal(product["rate"]) == Decimal(raw["UnitPrice"])
                        and product["taxable"] == raw.get("Taxable", False)
                        and product.get("salesTaxCode") == raw.get("SalesTaxCode"),
                        "Reopened product differs for " + uid)
                continue
            contact = people.get(key)
            if controls.get("evidenceVersion"):
                name = raw["DisplayName"].strip() + (" (inactive)" if raw.get("Active") is False else "")
                qualified = name[:150] + (" [Xero " if "xero" in controls else " [QBO ") + uid + "]"
                require(contact and contact["name"] in (name, qualified), "Reopened contact name differs for " + uid)
            verify_custom(raw, contact or {}, uid)
            address = raw.get("BillAddr") or {}
            text = ", ".join(str(address[k]) for k in ("Line1", "Line2", "Line3", "Line4", "Line5",
                             "City", "CountrySubDivisionCode", "PostalCode", "Country") if address.get(k))
            require(contact and contact["kind"] == kind
                    and contact.get("phone", "") == ((raw.get("PrimaryPhone") or {}).get("FreeFormNumber") or "")
                    and contact["email"] == ((raw.get("PrimaryEmailAddr") or {}).get("Address") or "").strip()
                    and contact["address"] == text.strip(),
                    "Reopened contact details differ for " + uid + ". Check address and email length.")


    if controls.get("evidenceVersion"):
        verify_evidence(state, controls, originals, rows)


def product_labels(products):
    """The working catalog has a case-insensitive unique name. Resolve groups before inserting."""
    groups = {}
    labels = {}
    for uid, obj in products.items():
        label = (obj.get("FullyQualifiedName") or obj.get("Name") or "").strip()
        labels[uid] = label
        groups.setdefault(label.casefold(), []).append(uid)
    reserved = set(groups)
    for name, ids in sorted(groups.items()):
        if not name or len(ids) == 1:
            continue
        for uid in sorted(ids):
            key = products[uid].get("Sku") or uid
            suffix = f" [{key}]"
            require(len(suffix) < 150, "Shorten the product code to distinguish duplicate product names.")
            candidate = labels[uid][:150-len(suffix)].rstrip() + suffix
            index = 1
            while candidate.casefold() in reserved:
                index += 1
                tail = f" [{key} #{index}]"
                require(len(tail) < 150, "Shorten the product code to distinguish duplicate product names.")
                candidate = labels[uid][:150-len(tail)].rstrip() + tail
            reserved.add(candidate.casefold())
            labels[uid] = candidate
    return labels


def verify_evidence(state, controls, originals, rows):
    """Cross-check user-facing values against the capture, including both sides of links."""
    from collections import defaultdict
    from migration import cents
    from import_review import original_lines
    from qbo_inventory import sale_proof, sale_summary
    from xero_files.document_lines import display_items

    roles = (controls.get("xero") or controls["qbo"])["roles"]
    chart = {a["name"]:a["role"] for a in state["accounts"]}
    require(all(chart.get(name) == role for name,role in roles.items()), "Reopened account role differs.")
    cash = sum(cents(v) for name,v in controls["movement"].items() if roles.get(name) == "BANK")
    require(state["reports"]["cash"]["closing"] == cash, "Reopened cash closing balance differs.")
    bank_ids = {a["name"]:a["id"] for a in state["accounts"] if a["role"]=="BANK"}
    statements = set()
    marked, cleared = set(), set()
    for uid, proof in controls.get("manualDetails",{}).items():
        for name, value in proof.get("bankEvidence",{}).items():
            bank = bank_ids[name]
            if value is True:
                marked.add((uid,bank))
                continue
            timeline = value if isinstance(value,list) else [value]
            statements.update((bank,v["day"]) for v in timeline)
            if timeline[-1].get("marked"):
                marked.add((uid,bank))
            if timeline[-1].get("cleared", True):
                cleared.add((uid,bank))
    require(len(statements) == len(state["statements"]) and
            statements == {(r["account"],r["day"]) for r in state["statements"]},
            "Reopened bank statements differ.")
    for name, expected in (("marked",marked),("cleared",cleared)):
        require(expected == {(a["num"],bank) for a in state["acts"] for bank in a.get(name,[])},
                "Reopened bank flags differ.")
    by_id = {a["id"]:a for a in state["acts"]}
    people = {p["id"]:p for p in state["contacts"]}
    sources = defaultdict(list)
    for row in rows:
        sources[row[1]].append(row)
    forward, reverse = Counter(), Counter()
    grouped = {}
    for key, group in controls.get("creditGroups", {}).items():
        members = {n:cents(v) for n,v in {**group["credits"], **group["charges"]}.items()}
        if cents(group["cash"]):
            members[key] = cents(group["cash"])
        for n in members:
            grouped[key,n] = (group["day"],members)
    for act in state["acts"]:
        uid = act["num"]
        detail = act["detail"]
        entry = sources[uid][0]
        raw = originals.get(entry[3], {}).get(uid, {})
        require(detail.get("sourceId") == uid and (act["ref"] or "") == (entry[4] or ""),
                "Reopened transaction reference or ID differs for " + uid)
        if raw:
            require(detail.get("sourceRef") == (raw.get("DocNumber") or raw.get("PaymentRefNum") or ""),
                    "Reopened source reference differs for " + uid)
        if act["contact"]:
            person = people.get(act["contact"])
            require(person and act["party"] == person["name"], "Reopened contact name differs for " + uid)
            if uid in controls["documents"]:
                require(detail.get("partyFields", {}) == (person.get("custom") or {}),
                        "Reopened contact fields differ for " + uid)
        if entry[3] in ("Invoice","Bill","CreditMemo","VendorCredit"):
            lines = raw.get("Line", [])
            require([{k:v for k,v in line.items() if k != "OwnBookFields"}
                     for line in detail.get("sourceLines", [])] == lines,
                    "Reopened source lines differ for " + uid)
            display = display_items(lines, raw["TotalAmt"]) if "xero" in controls and lines else original_lines(raw)
            if not display and (proof := sale_proof(controls, uid)):
                require(cents(proof["amount"]) == cents(controls["documents"][uid]["amount"]),
                        "Reopened sale amount differs for " + uid)
                display = sale_summary(proof)
            if not display:
                display = [dict(description=r[6] or r[7], amount=str(Decimal(r[8]+r[9]).scaleb(-2)))
                           for r in sources[uid] if (r[9] if entry[3]=="Invoice" else r[8])]
            def amounts(items):
                return [(v.get("description"),cents(v["amount"])) for v in items]
            require(amounts(display) == amounts(detail.get("items", [])),
                    "Reopened document items differ for " + uid)
        for link in act.get("links", []):
            if link.get("reportOnly") or "offset" in link:
                continue
            if "members" in link:
                proof = grouped.pop((link["num"],uid), None)
                require(proof and proof[0] == link["day"] and proof[1][uid] == link["amount"]
                        and sorted((m["num"],m["amount"]) for m in link["members"]) ==
                        sorted((n,v) for n,v in proof[1].items() if n != uid)
                        and all(by_id.get(m["id"],{}).get("num") == m["num"] for m in link["members"]),
                        "Reopened credit allocation differs for " + uid)
                continue
            other = by_id.get(link.get("id"))
            require(other and other["num"] == link["num"], "Reopened linked transaction differs for " + uid)
            forward[uid,other["num"],link["amount"],link["day"]] += 1
            reverse[other["num"],uid,link["amount"],link["day"]] += 1
    require(not grouped, "Missing reopened credit allocation.")
    require(forward == reverse, "Reopened payment allocation differs on the document side.")
