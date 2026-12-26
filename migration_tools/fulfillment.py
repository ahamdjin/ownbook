"""Map imported quantities to one draft and subsequent posted portions."""

import json
from decimal import Decimal

import invoicing
from relationships import local_id
from migration import require


def batches(conn):
    tables = set(conn.exec_driver_sql(
        "SELECT name FROM sqlite_master WHERE name IN ('form_batches','source_forms','corrections')"
    ).scalars())
    if "source_forms" not in tables:
        return {}
    corrected = set(conn.exec_driver_sql("SELECT original FROM corrections").scalars()) if "corrections" in tables else set()
    result = {}
    if "form_batches" in tables:
        for key, entry, payload in conn.exec_driver_sql(
            "SELECT form,activity,quantities FROM form_batches ORDER BY rowid"
        ):
            result.setdefault(key, []).append(dict(activity=entry, corrected=entry in corrected, quantities=json.loads(payload)))

    # Older full conversions only stored the activity on the form. Read those
    # links without writing to the book. An edited replacement still consumes
    # the original order and must never grant a second conversion.
    replacements = set(conn.exec_driver_sql(
        "SELECT json_extract(detail,'$.replaces') FROM activity WHERE json_extract(detail,'$.replaces') IS NOT NULL"
    ).scalars()) if corrected else set()
    for key, entry, payload in conn.exec_driver_sql(
        "SELECT id,activity,template FROM source_forms WHERE activity IS NOT NULL AND template IS NOT NULL"
    ):
        if key in result:
            continue
        result[key] = [dict(activity=entry, corrected=entry in corrected and entry not in replacements,
                            quantities=_quantities(json.loads(payload)))]
    return result


def _quantities(template):
    return [line["qty"] for line in template["items"]]


def _record(conn, key, quantities, activity=None):
    conn.exec_driver_sql("""CREATE TABLE IF NOT EXISTS form_batches(
        form INTEGER NOT NULL REFERENCES source_forms(id), activity INTEGER UNIQUE REFERENCES activity(id),
        quantities TEXT NOT NULL)""")
    conn.exec_driver_sql("INSERT INTO form_batches(form,activity,quantities) VALUES(?,?,?)",
                         (key, activity, json.dumps([str(q) for q in quantities])))


def remaining(template, parts):
    lines = template["items"]
    if (template.get("currency", "USD") != "USD" or template.get("taxRate")
            or Decimal(template.get("invoice", {}).get("discount") or "0")
            or any(Decimal(x["rate"]) * 100 % 1 or Decimal(x["qty"]) * Decimal(x["rate"]) * 100 % 1
                   for x in lines)):
        return []
    return [dict(name=x["description"], ordered=x["qty"], rate=x["rate"],
                 remaining=str(Decimal(x["qty"]) - sum(
                     Decimal(p["quantities"][i]) for p in parts if p["activity"] and not p["corrected"])))
            for i, x in enumerate(lines)]


def reserve(conn, key, draft, quantities):
    parts = batches(conn).get(key, [])
    lines = remaining(draft, parts)
    require(all(x["activity"] for x in parts), "Open the existing draft first")
    if not lines:
        require(quantities is None and all(x["corrected"] for x in parts), "Cannot split this order")
        _record(conn, key, _quantities(draft))
        return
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
    _record(conn, key, quantities)


def validate(conn, key, template, p):
    parts = batches(conn).get(key, [])
    if parts:
        require(not parts[-1]["activity"], "No active order draft")
        quantities = parts[-1]["quantities"]
    else:
        # An unbatched draft created by an older version is for the full order.
        quantities = _quantities(template)
        _record(conn, key, quantities)
    expected = [(line, Decimal(q)) for line, q in zip(template["items"], quantities, strict=True) if Decimal(q)]
    original = template.get("invoice", {})
    invoice = p.get("invoice", {})
    discount = invoicing.decimal(original.get("discount") or 0)
    require(len(p["items"]) == len(expected)
            and ("invoice" in p) == ("invoice" in template)
            and (p.get("currency") or "USD") == (template.get("currency") or "USD")
            and invoicing.decimal(p.get("taxRate") or 0) == invoicing.decimal(template.get("taxRate") or 0)
            and invoicing.decimal(invoice.get("discount") or 0) == discount
            and (not discount or invoice.get("discountType", "percent") == original.get("discountType", "percent")),
            "Keep this order's original lines, currency and terms")
    for row, (source, qty) in zip(p["items"], expected):
        rate = Decimal(source["rate"])
        amount = invoicing.cents(qty * rate)
        require(local_id(row["account"]) == source["account"] and invoicing.decimal(row["qty"]) == qty
                and invoicing.decimal(row["rate"]) == rate
                and row.get("product", "") == source.get("product", "")
                and bool(row.get("taxable")) == bool(source.get("taxable"))
                and ("invoice" in template or invoicing.decimal(row["amount"], 2) * 100 == amount),
                "Line account, product, quantity and price must match the selected order portion")
        row["amount"] = invoicing.money(amount)
        row["taxable"] = bool(source.get("taxable"))
        if source.get("sourceStockId"):
            row["sourceStockId"] = source["sourceStockId"]
        else:
            row.pop("sourceStockId", None)


def finish(conn, key, activity):
    parts = batches(conn).get(key, [])
    require(parts and not parts[-1]["activity"], "No active order draft")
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


def released(parts, activity):
    return any(part["activity"] == activity and part["corrected"] for part in parts)


def recover(conn, key, activity):
    """Preserve the old corrected full conversion before reserving a new draft."""
    parts = batches(conn).get(key, [])
    if not released(parts, activity):
        return False
    _record(conn, key, parts[0]["quantities"], activity)
    conn.exec_driver_sql("UPDATE source_forms SET activity=NULL WHERE id=?", (key,))
    return True
