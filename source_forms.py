"""Nonposting QuickBooks source documents, isolated from journal reconstruction."""

import json
from collections import Counter, defaultdict
from datetime import date, timedelta

import invoicing
from migration_tools import fulfillment
from migration import cents, require
import migration_extras
from source_categories import transaction_categories

TYPES = {"Estimate": ("Customer", "Invoice"), "PurchaseOrder": ("Vendor", "Bill")}


def string(x):
    return (
        str(x) if isinstance(x, (int, str, float)) and not isinstance(x, bool) else ""
    )


def ref(row, field):
    value = row.get(field)
    return string(value.get("value")) if isinstance(value, dict) else ""


def links(row):
    if isinstance(row, list):
        for child in row:
            yield from links(child)
    elif isinstance(row, dict):
        for name, value in row.items():
            if name == "LinkedTxn" and value:
                for link in value if isinstance(value, list) else [value]:
                    link = link if isinstance(link, dict) else {}
                    yield string(link.get("TxnType")), string(link.get("TxnId"))
            elif isinstance(value, (dict, list)):
                yield from links(value)


def template(form, originals, accounts):
    """Conservative conversion of simple, completely mapped USD lines only."""
    raw = form["raw"]
    sale = form["kind"] == "Estimate"
    require(form["contact"], "Check the customer or vendor in QuickBooks.")
    require(
        not form["links"],
        "Review the linked transactions before entering any remaining amount.",
    )
    require(
        form["status"] in (("Accepted", "Pending") if sale else ("Open",)),
        "Only open orders and pending or accepted estimates can start drafts.",
    )
    orders, due_days = migration_extras.order_tools()
    if orders is None:
        require(
            form["currency"] == "USD"
            and not any(
                key in raw
                for key in (
                    "SalesTermRef",
                    "TermRef",
                    "TxnTaxDetail",
                    "ExchangeRate",
                    "GlobalTaxCalculation",
                )
            ),
            migration_extras.REVIEW,
        )
    rates = set()
    terms, discount_cents = {}, 0
    items = []
    for line in raw["Line"]:
        kind = line["DetailType"]
        if kind == "DiscountLineDetail":
            require(orders is not None, migration_extras.REVIEW)
            require(not terms, "Review multiple discounts.")
            terms, discount_cents = orders.discount(line, raw, sale)
            continue
        if kind == "SubTotalLineDetail":
            continue
        require(
            kind
            in (
                ("SalesItemLineDetail",)
                if sale
                else ("AccountBasedExpenseLineDetail", "ItemBasedExpenseLineDetail")
            ),
            "Review discounts or other special lines in the original.",
        )
        detail = line[kind]
        require(not terms, "Review items following a discount.")
        require(
            not detail.get("TaxCodeRef") or ref(detail, "TaxCodeRef"),
            "Check the missing tax code ID.",
        )
        code = ref(detail, "TaxCodeRef")
        if orders is None:
            require(code in ("", "NON"), migration_extras.REVIEW)
            percent = 0
        else:
            percent = orders.tax_rate(code, raw, originals, sale)
        if percent:
            rates.add(percent)
        require(
            detail.get("BillableStatus") in (None, "NotBillable")
            and not line.get("ProjectRef")
            and not detail.get("ProjectRef"),
            "Review tax, project or billable details before entering this manually.",
        )
        item = {}
        stock_id = None
        if kind == "AccountBasedExpenseLineDetail":
            uid = ref(detail, "AccountRef")
        else:
            require(
                "Item" in originals["_complete"], "Check the incomplete product list."
            )
            item = originals.get("Item", {}).get(ref(detail, "ItemRef"), {})
            require(item.get("Active") is not False, "Check the product status.")
            if item.get("Type") == "Inventory":
                require(orders is not None, migration_extras.REVIEW)
                stock_id = ref(detail, "ItemRef")
                require(
                    not sale
                    and form["currency"] == "USD"
                    and not percent
                    and stock_id in originals.get("_stockIds", set()),
                    "Inventory requires a matched opening quantity and an untaxed USD purchase order.",
                )
                uid = ref(item, "AssetAccountRef")
            else:
                require(
                    item.get("Type") in ("Service", "NonInventory"),
                    "Check the product type.",
                )
                uid = ref(item, "IncomeAccountRef" if sale else "ExpenseAccountRef")
        local, role = accounts.get(uid, (None, None))
        expected = (
            "CURRENT_ASSET"
            if stock_id
            else ("OPERATING_REVENUE" if sale else "OPERATING_EXPENSE")
        )
        require(
            local and role == expected,
            "Check the account assigned to each line.",
        )
        amount = cents(str(line["Amount"]))
        qty = invoicing.decimal(detail.get("Qty", 1))
        rate = invoicing.decimal(detail.get("UnitPrice", line["Amount"]))
        require(
            amount > 0 and invoicing.cents(qty * rate) == amount,
            "Check line quantities and rates.",
        )
        name = invoicing.text(item.get("Name", ""), 150)
        items.append(
            dict(
                account=local,
                description=invoicing.text(
                    line.get("Description") or name or originals["Account"][uid]["Name"]
                ),
                amount=invoicing.money(amount),
                product=name,
                qty=str(qty),
                rate=str(rate),
                taxable=bool(percent),
                **({"sourceStockId": stock_id} if stock_id else {}),
            )
        )
    draft = dict(
        kind=form["target"],
        contact=form["contact"],
        items=items,
        description=form["title"],
        taxRate="",
    )
    if sale:
        draft["invoice"] = dict(
            reference=invoicing.text(form["title"], 150), terms="custom", **terms
        )
    if orders is None:
        total = invoicing.price({"invoice": {}, **draft})["total"]
        require(total == cents(form["amount"]), "Check the original document total.")
        return draft
    days = due_days(raw, originals)
    if days is not None:
        draft["sourceDueDays"] = days
        if sale and str(days) in invoicing.TERMS:
            draft["invoice"]["terms"] = str(days)
    return orders.apply_terms(draft, form, rates, discount_cents)


def seed(conn, originals, parties, activities, source_files, chart):
    rows = originals.get("_forms", [])
    if not rows:
        return
    conn.exec_driver_sql("""CREATE TABLE source_forms (
        id INTEGER PRIMARY KEY, body TEXT NOT NULL, template TEXT,
        draft INTEGER UNIQUE, activity INTEGER UNIQUE)""")
    accounts = {
        uid: (local, chart[local]["role"])
        for uid, local in conn.exec_driver_sql(
            "SELECT source_id,local_id FROM source_directory WHERE kind='Account' AND active=1 AND local_id IS NOT NULL"
        )
    }
    originals = dict(
        originals,
        _stockIds={r["id"] for r in (originals.get("_stock") or {}).get("rows", [])},
    )
    reverse = defaultdict(set)
    for kind, group in originals.items():
        if kind.startswith("_"):
            continue
        for uid, obj in group.items():
            for target in links(obj):
                if target[0] in TYPES:
                    reverse[target].add((kind, uid))
    counts = Counter((kind, string(row.get("Id"))) for kind, row in rows)
    for kind, raw in rows:
        uid = string(raw.get("Id"))
        key = kind, uid
        good = bool(uid) and counts[key] == 1
        role, target = TYPES[kind]
        party = ref(raw, role + "Ref")
        person = originals.get(role, {}).get(party, {})
        source_party = raw.get(role + "Ref")
        source_name = (
            string(source_party.get("name")) if isinstance(source_party, dict) else ""
        )
        number = string(raw.get("DocNumber")) or uid or "Unknown ID"
        related = []
        for entity, other in sorted(
            set(links(raw)) | (reverse[key] if good else set())
        ):
            doc = originals.get(entity, {}) if not entity.startswith("_") else {}
            doc = doc.get(other, {})
            linked = (
                activities.get((entity, other))
                if good and party and ref(doc, role + "Ref") == party
                else None
            )
            related.append(
                dict(
                    kind=entity,
                    sourceId=other,
                    number=string(doc.get("DocNumber")) or other,
                    activity=linked,
                )
            )
        form = dict(
            kind=kind,
            title=("Estimate " if kind == "Estimate" else "Purchase order ") + number,
            sourceId=uid,
            target=target,
            day=string(raw.get("TxnDate")),
            party=string(person.get("DisplayName")) or source_name or party,
            contact=parties.get((role, party))
            if person.get("Active") is not False
            else None,
            status=string(raw.get("POStatus") or raw.get("TxnStatus")),
            amount=string(raw.get("TotalAmt")),
            currency=ref(raw, "CurrencyRef")
            or ("USD" if not raw.get("CurrencyRef") else "Unknown"),
            links=related,
            files=source_files.get(key, []) if good else [],
            raw=raw,
            categories=transaction_categories(raw, originals),
        )
        draft = None
        try:
            require(
                good, "Missing or repeated source ID. Compare the original records."
            )
            require(
                kind in originals["_complete"],
                "Incomplete capture. Check the original list.",
            )
            try:
                issued = date.fromisoformat(form["day"])
            except ValueError:
                raise ValueError("Check the missing or invalid source date.") from None
            require(
                issued <= date.fromisoformat(originals["_through"]),
                "Beyond this backup’s ledger period.",
            )
            draft = template(form, originals, accounts)
            form["stockPurchase"] = any(
                "sourceStockId" in item for item in draft["items"]
            )
            form["draftTaxRate"] = draft["taxRate"]
            form["draftRate"] = draft.get("rate")
            form["dueDays"] = draft.get("sourceDueDays")
        except (
            ValueError,
            TypeError,
            ArithmeticError,
            AttributeError,
            KeyError,
        ) as error:
            form["reason"] = (
                str(error)
                if isinstance(error, ValueError)
                else "Review the original fields and line amounts."
            )
        conn.exec_driver_sql(
            "INSERT INTO source_forms(body,template) VALUES (?,?)",
            (json.dumps(form), json.dumps(draft) if draft else None),
        )


def installed(conn):
    return conn.exec_driver_sql(
        "SELECT 1 FROM sqlite_master WHERE name='source_forms'"
    ).scalar()


def snapshot(conn):
    if not installed(conn):
        return []
    grouped = fulfillment.batches(conn)
    result = []
    for key, body, template, draft, act in conn.exec_driver_sql(
        "SELECT id,body,template,draft,activity FROM source_forms ORDER BY id"
    ):
        parts = grouped.get(key, [])
        if act and fulfillment.released(parts, act):
            act = None
        row = dict(json.loads(body), id=key, draft=draft, activity=act)
        if parts:
            row["parts"] = parts
        if template and not act and not draft:
            row["availableLines"] = fulfillment.remaining(json.loads(template), parts)
        result.append(row)
    return result


def start(conn, key, quantities=None):
    require(installed(conn) and type(key) is int, "Select an imported form")
    row = conn.exec_driver_sql(
        "SELECT template,draft,activity FROM source_forms WHERE id=?", (key,)
    ).first()
    require(row and row[0], "This form is available for review only")
    require(
        not row[1] and (not row[2] or fulfillment.recover(conn, key, row[2])),
        "Open the document already created for this form"
    )
    today = date.today()
    draft = json.loads(row[0])
    fulfillment.reserve(conn, key, draft, quantities)
    days = draft.pop("sourceDueDays", 30)
    return dict(
        draft,
        op="draft",
        day=today.isoformat(),
        due=(today + timedelta(days=days)).isoformat(),
    )


def linked(conn, p):
    if not p.get("draft") or not installed(conn):
        return None
    row = conn.exec_driver_sql(
        "SELECT id,template FROM source_forms WHERE draft=?", (p["draft"],)
    ).first()
    if row:
        initial = json.loads(row[1])
        require(
            p["kind"] == initial["kind"]
            and str(p.get("contact")) == str(initial["contact"])
            and not p.get("frequency"),
            "Keep the imported form’s customer or vendor and document type. Recurring entries are separate.",
        )
        fulfillment.validate(conn, row[0], initial, p)
        return row[0]


def bind(conn, key, result, posted):
    if key:
        complete = posted and fulfillment.finish(conn, key, result)
        conn.exec_driver_sql(
            "UPDATE source_forms SET draft=?,activity=? WHERE id=?",
            (None if posted else result, result if complete else None, key),
        )
    return result
