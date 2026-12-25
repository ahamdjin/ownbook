"""Preview and import catalog CSVs with the same validation on both paths."""

import csv
import io
import re

import invoicing
from migration import require

ALIASES = {
    "name": ("name", "product", "service", "item", "itemname", "productservice", "productservicename"),
    "rate": ("rate", "price", "salesprice", "salesrate", "unitprice", "salesunitprice", "salespricerate"),
    "account": ("account", "incomeaccount", "salesaccount", "revenueaccount"),
    "unit": ("unit", "billingunit", "uom"),
    "taxable": ("taxable", "istaxable", "taxableyn"),
    "description": ("description", "salesdescription", "productdescription"),
}


def prepare(c, p, accounts, *, commit=False):
    raw = p.get("body")
    require(isinstance(raw, str) and 0 < len(raw) <= 2_000_000 and "\0" not in raw,
            "Choose a UTF-8 CSV up to 2 million characters.")
    reader = csv.reader(io.StringIO(raw.lstrip("\ufeff"), newline=""), strict=True)
    try:
        headers = [h.strip() for h in next(reader, [])]
        require(1 <= len(headers) <= 100, "Use a header row with up to 100 columns.")
        rows = []
        for values in reader:
            if any(cell.strip() for cell in values):
                rows.append((reader.line_num, values))
            require(len(rows) <= 1000, "Import up to 1,000 items per file.")
        require(rows, "No product rows found.")
    except csv.Error as e:
        raise ValueError(f"Row {reader.line_num}: {e}") from None
    normalized = [re.sub("[^a-z0-9]", "", h.casefold()) for h in headers]
    mapping = p.get("mapping")
    if mapping is None and not commit:
        mapping = {}
        for key, names in ALIASES.items():
            hits = [i for i, h in enumerate(normalized) if h in names]
            if len(hits) == 1:
                mapping[key] = hits[0]
    require(isinstance(mapping, dict) and set(mapping) <= ALIASES.keys()
            and all(type(i) is int and 0 <= i < len(headers) for i in mapping.values()),
            "Check the CSV column mapping.")
    missing = [k for k in ("name", "rate") if k not in mapping]
    errors = []
    if missing:
        errors.append("Choose columns for " + " and ".join(missing) + ".")
    if len(set(mapping.values())) != len(mapping):
        errors.append("Use each column only once.")
    default = str(p.get("income") or "")
    available = {str(i): a["name"] for i, a in accounts.items() if a["role"] == "OPERATING_REVENUE"}
    if "account" not in mapping and default not in available:
        errors.append("Map an income account or select a default.")
    existing = {r["name"].strip().casefold() for r in invoicing.snapshot(c)["products"]}
    seen = set()
    items = []
    if not errors:
        for n, cells in rows:
            try:
                require(len(cells) == len(headers), "Column count differs from header.")
                row = {key: cells[i].strip() for key, i in mapping.items()}
                name = invoicing.text(row["name"], 150, True)
                key = name.casefold()
                require(key not in existing, f"{name} already exists.")
                require(key not in seen, f"Repeated product {name}.")
                seen.add(key)
                account = row.get("account", "").casefold()
                hits = [i for i, label in available.items() if label.casefold() == account] if account else [default]
                require(len(hits) == 1 and hits[0] in available, "Choose an unambiguous income account.")
                rate = invoicing.decimal(row["rate"])
                require(rate < 1000000000, "Unit price is too large.")
                unit = (row.get("unit") or "Item").title()
                require(unit in ("Service", "Item", "Hour"), "Unit must be Item, Service or Hour.")
                flag = row.get("taxable", "").casefold()
                require(flag in ("", "y", "yes", "true", "1", "n", "no", "false", "0"), "Check taxable flag.")
                items.append(dict(name=name, rate=str(rate), account=int(hits[0]), unit=unit,
                                  taxable=flag in ("yes", "true", "y", "1"),
                                  description=invoicing.text(row.get("description", ""))))
            except ValueError as e:
                errors.append(f"Row {n}: {e}")
    if commit:
        if errors:
            raise ValueError(errors[0])
        return [invoicing.product(c, item, accounts, imported=True) for item in items]
    return dict(headers=headers, mapping=mapping, errors=errors, preview=items[:10], count=len(rows),
                ignored=[h or f"Column {i+1}" for i,h in enumerate(headers) if i not in mapping.values()])
