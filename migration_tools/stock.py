"""Compare a warehouse count with the imported quantity and confirmed purchase bills."""

from datetime import date
from decimal import Decimal
import json

import invoicing
import source_snapshots
from migration import require


def position(opening, forms, acts, today):
    by_id = {a["id"]: a for a in acts}
    stock = {row["id"]: dict(row, purchases=[], tracked=Decimal(row["quantity"]),
                             trackedValue=Decimal(row["value"])) for row in opening}
    for form in forms:
        if not form.get("stockPurchase"):
            continue
        keys = {p["activity"] for p in form.get("parts", [])} | {form.get("activity")}
        for key in sorted(k for k in keys if k):
            act = by_id.get(key)
            if not act or act["kind"] != "Bill" or act.get("correction") or act["day"] > today:
                continue
            for line in act["detail"]["items"]:
                row = stock.get(line.get("sourceStockId"))
                if not row or str(line["account"]) != str(row["account"]):
                    continue
                qty, cost = Decimal(line["qty"]), Decimal(line["amount"])
                row["tracked"] += qty
                row["trackedValue"] += cost
                row["purchases"].append(dict(id=key, number=act["num"], day=act["day"], qty=str(qty), value=str(cost)))
    return [dict(row, tracked=str(row["tracked"]), trackedValue=str(row["trackedValue"])) for row in stock.values()]


def counts(conn):
    if not conn.exec_driver_sql("SELECT 1 FROM sqlite_master WHERE name='stock_counts'").scalar():
        return []
    return [dict(json.loads(body), id=i) for i,body in conn.exec_driver_sql(
        "SELECT id,body FROM stock_counts ORDER BY id DESC")]


def count(conn, p, forms, acts):
    today = date.today().isoformat()
    row = next((x for x in position(source_snapshots.stock_snapshot(conn), forms, acts, today)
                if x["id"] == p["item"]), None)
    require(row and row["day"] <= today, "Select an imported product")
    locations = {}
    seen = set()
    require(isinstance(p["locations"], list) and 0 < len(p["locations"]) <= 200, "Enter warehouse counts")
    for entry in p["locations"]:
        name = invoicing.text(entry["warehouse"], 120, True)
        # Compare names as displayed in count history. Preserve the entered label.
        identity = " ".join(name.split()).casefold()
        require(identity not in seen, "Count each warehouse once per product")
        seen.add(identity)
        locations[name] = str(invoicing.decimal(entry["quantity"]))
    actual = sum(Decimal(q) for q in locations.values())
    payload = dict(item=row["id"], day=today, locations=locations, counted=str(actual),
                   tracked=row["tracked"], difference=str(actual-Decimal(row["tracked"])),
                   note=invoicing.text(p.get("note","")))
    conn.exec_driver_sql("CREATE TABLE IF NOT EXISTS stock_counts(id INTEGER PRIMARY KEY, body TEXT NOT NULL)")
    return conn.exec_driver_sql("INSERT INTO stock_counts(body) VALUES(?)", (json.dumps(payload),)).lastrowid
