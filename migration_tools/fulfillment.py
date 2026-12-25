"""Map explicitly selected quantities to one draft and subsequent posted portions."""

import json
from decimal import Decimal

import invoicing
from migration import require


def batches(conn):
    if not conn.exec_driver_sql("SELECT 1 FROM sqlite_master WHERE name='form_batches'").scalar():
        return {}
    corrected = set(conn.exec_driver_sql("SELECT original FROM corrections").scalars()) if conn.exec_driver_sql(
        "SELECT 1 FROM sqlite_master WHERE name='corrections'").scalar() else set()
    result = {}
    for key, entry, payload in conn.exec_driver_sql(
        "SELECT form,activity,quantities FROM form_batches ORDER BY rowid"
    ):
        result.setdefault(key, []).append(dict(activity=entry, corrected=entry in corrected, quantities=json.loads(payload)))
    return result


def remaining(template, parts):
    lines = template["items"]
    if (template.get("currency", "USD") != "USD" or template.get("taxRate")
            or Decimal(template.get("invoice", {}).get("discount") or "0")
            or any(Decimal(x["rate"]) * 100 % 1 for x in lines)):
        return []
    return [dict(name=x["description"], ordered=x["qty"], rate=x["rate"],
                 remaining=str(Decimal(x["qty"]) - sum(
                     Decimal(p["quantities"][i]) for p in parts if p["activity"] and not p["corrected"])))
            for i, x in enumerate(lines)]


def reserve(conn, key, draft, quantities):
    parts = batches(conn).get(key, [])
    lines = remaining(draft, parts)
    if quantities is None and not parts and not any(x.get("sourceStockId") for x in draft["items"]):
        return
    require(lines and all(x.get("activity") for x in parts), "Cannot split this order")
    if quantities is None:
        quantities = [x["remaining"] for x in lines]
    require(type(quantities) is list and len(quantities) == len(lines), "Check order lines")
    selected = []
    for qty, line, item in zip(quantities, lines, draft["items"]):
        value = invoicing.decimal(qty)
        require(value <= Decimal(line["remaining"]), "Quantity exceeds the unbilled order balance")
        if value:
            extended = value * Decimal(line["rate"])
            require(extended * 100 % 1 == 0, "Use a quantity worth an exact number of cents")
            selected.append(dict(item, qty=str(value), amount=invoicing.money(invoicing.cents(extended))))
    require(selected, "Choose a positive quantity")
    draft["items"] = selected
    conn.exec_driver_sql("""CREATE TABLE IF NOT EXISTS form_batches(
        form INTEGER NOT NULL REFERENCES source_forms(id), activity INTEGER UNIQUE REFERENCES activity(id),
        quantities TEXT NOT NULL)""")
    conn.exec_driver_sql("INSERT INTO form_batches(form,quantities) VALUES(?,?)",
                         (key, json.dumps([str(q) for q in quantities])))


def validate(conn, key, template, p):
    parts = batches(conn).get(key, [])
    if not parts:
        return
    require(not parts[-1]["activity"], "No active order draft")
    expected = [(line, Decimal(q)) for line,q in zip(template["items"], parts[-1]["quantities"]) if Decimal(q)]
    require(len(p["items"]) == len(expected) and (p.get("currency") or "USD") == "USD"
            and invoicing.decimal(p.get("taxRate") or 0) == 0
            and invoicing.decimal(p.get("invoice", {}).get("discount") or 0) == 0,
            "Keep this order's original lines, currency and terms")
    for row, (source, qty) in zip(p["items"], expected):
        rate = Decimal(source["rate"])
        require(int(row["account"]) == source["account"] and invoicing.decimal(row["qty"]) == qty
                and invoicing.decimal(row["rate"]) == rate
                and row.get("product", "") == source.get("product", "")
                and (p["kind"] == "Invoice" and "invoice" in p
                     or invoicing.decimal(row["amount"], 2) == qty * rate),
                "Line account, product, quantity and price must match the selected order portion")
        if source.get("sourceStockId"):
            row["sourceStockId"] = source["sourceStockId"]
        else:
            row.pop("sourceStockId", None)


def finish(conn, key, activity):
    parts = batches(conn).get(key, [])
    if not parts:
        return True
    template = json.loads(conn.exec_driver_sql("SELECT template FROM source_forms WHERE id=?", (key,)).scalar())
    require(conn.exec_driver_sql("UPDATE form_batches SET activity=? WHERE form=? AND activity IS NULL",
                                 (activity, key)).rowcount == 1, "Order draft changed")
    parts[-1]["activity"] = activity
    return all(Decimal(line["remaining"]) == 0 for line in remaining(template, parts))


def reopen(conn, activity):
    """Keep the correction trail but allow the canceled quantities to be billed again."""
    if conn.exec_driver_sql("SELECT 1 FROM sqlite_master WHERE name='form_batches'").scalar():
        conn.exec_driver_sql("""UPDATE source_forms SET activity=NULL
            WHERE id IN (SELECT form FROM form_batches WHERE activity=?)""", (activity,))
