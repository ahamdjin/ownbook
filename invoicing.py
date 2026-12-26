"""Book-local invoice settings, catalog, file storage and deterministic pricing."""

import base64
import hashlib
import json
import re
from datetime import date, timedelta
from decimal import Decimal, ROUND_HALF_UP

from relationships import local_id
from migration import require

DEFAULTS = dict(template="Classic", color="#2969df", terms="30", taxRate="",
                business="", address="", email="", phone="", notes="", instructions="")
TERMS = ("0", "7", "14", "15", "30", "45", "60", "90")
TYPES = {"image/png": b"\x89PNG\r\n\x1a\n", "image/jpeg": b"\xff\xd8\xff",
         "application/pdf": b"%PDF-"}


SOURCE_DOWNLOAD = "application/octet-stream"


def source_mime(body, *, download=False):
    """Keep source-only attachments separate from displayable invoice files."""
    return next((mime for mime, prefix in TYPES.items() if body.startswith(prefix)),
                SOURCE_DOWNLOAD if download else None)


def install(c):
    c.exec_driver_sql("CREATE TABLE IF NOT EXISTS invoice_settings (id INTEGER PRIMARY KEY, settings TEXT)")
    c.exec_driver_sql("""CREATE TABLE IF NOT EXISTS invoice_products
        (id INTEGER PRIMARY KEY, name TEXT UNIQUE COLLATE NOCASE, data TEXT)""")
    c.exec_driver_sql("""CREATE TABLE IF NOT EXISTS invoice_files
        (id TEXT PRIMARY KEY, mime TEXT, content BLOB)""")


def settings(c):
    row = c.exec_driver_sql("SELECT settings FROM invoice_settings WHERE id=1").scalar()
    return {**DEFAULTS, **(json.loads(row) if row else {})}


def snapshot(c):
    if not c.exec_driver_sql("SELECT 1 FROM sqlite_master WHERE name='invoice_settings'").scalar():
        return dict(invoiceSettings=DEFAULTS.copy(), products=[])
    return dict(invoiceSettings=settings(c), products=[
        dict(json.loads(data), id=i, name=name)
        for i, name, data in c.exec_driver_sql("SELECT id,name,data FROM invoice_products ORDER BY name")])


def text(s, limit=500, required=False):
    require(isinstance(s, str) and len(s) <= limit and (not required or s.strip()),
            f"Check required fields and text length (maximum {limit} characters)")
    return s.strip()


def decimal(v, digits=4):
    raw = str(v)
    require(re.fullmatch(r"\d{1,10}(?:\.\d{1," + str(digits) + "})?", raw),
            f"Enter a nonnegative number with up to {digits} decimal places")
    return Decimal(raw)


def cents(amount):
    return int((amount * 100).quantize(Decimal(1), rounding=ROUND_HALF_UP))


def money(n):
    return format(Decimal(n).scaleb(-2), ".2f")


def file(c, f, logo=False):
    name = text(f["name"], 200, True)
    maximum = (1 if logo else 5) * 1024 * 1024
    if "data" in f:
        mime = f["mime"]
        require(mime in TYPES and len(f["data"]) <= maximum * 4 // 3 + 4, "Unsupported file or size")
        raw = base64.b64decode(f["data"], validate=True)
        require(raw.startswith(TYPES[mime]) and len(raw) <= maximum, "Invalid file or size")
        key = hashlib.sha256(raw).hexdigest()
        c.exec_driver_sql("INSERT OR IGNORE INTO invoice_files VALUES(?,?,?)", (key, mime, raw))
    else:
        key = f["id"]
    row = c.exec_driver_sql("SELECT mime,length(content) FROM invoice_files WHERE id=?", (key,)).first()
    require(row and row[0] in TYPES and row[1] <= maximum and (not logo or row[0].startswith("image/")), "File unavailable")
    return dict(name=name, id=key, mime=row[0], size=row[1])


def save_settings(c, p):
    data = {k: text(p.get(k, default), 2000 if k in ("notes","instructions") else 500)
            for k, default in DEFAULTS.items()}
    require(data["template"] in ("Classic", "Modern", "Compact") and data["terms"] in TERMS,
            "Choose a template and payment terms")
    require(re.fullmatch("#[0-9a-fA-F]{6}", data["color"]), "Invalid brand color")
    require(decimal(data["taxRate"] or 0) <= 100, "Tax cannot exceed 100%")
    if p.get("logo"):
        data["logo"] = file(c, p["logo"], True)
    c.exec_driver_sql("INSERT OR REPLACE INTO invoice_settings VALUES(1,?)", (json.dumps(data),))
    return 1


def product(c, p, accounts, *, imported=False):
    name = text(p["name"], 150, True)
    account = local_id(p["account"])
    require(accounts[account]["role"] == "OPERATING_REVENUE", "Choose an income account")
    rate = decimal(p["rate"], 4)
    # Imported variable-rate services can have no default price. The existing
    # invoice price check still requires a positive line total at posting.
    require((imported and rate == 0) or 0 < rate < 1000000000, "Enter a positive unit price")
    require(p["unit"] in ("Item", "Hour", "Service"), "Choose a billing unit")
    data = json.dumps(dict(rate=str(rate), unit=p["unit"], account=account,
                           taxable=bool(p["taxable"]), description=text(p.get("description",""))))
    if imported:
        data = json.dumps(dict(json.loads(data), **{k:p[k] for k in ("sku", "salesTaxCode") if p.get(k)}))
    if p.get("id"):
        existing = c.exec_driver_sql("SELECT data FROM invoice_products WHERE id=?", (p["id"],)).scalar()
        if existing:
            saved = json.loads(existing)
            data = json.dumps(dict(json.loads(data), **{k:saved[k] for k in ("sku", "salesTaxCode", "custom") if k in saved}))
        require(c.exec_driver_sql("UPDATE invoice_products SET name=?,data=? WHERE id=?",
                                  (name, data, p["id"])).rowcount == 1, "Item unavailable")
        return p["id"]
    return c.exec_driver_sql("INSERT INTO invoice_products(name,data) VALUES(?,?)", (name, data)).lastrowid


def price(p, preview=False):
    """Round extended lines, distribute pre-tax discount in cents, tax the taxable net once."""
    lines = p["items"]
    require(0 < len(lines) <= 100, "Provide 1 to 100 lines")
    gross = []
    for row in lines:
        qty = decimal(row.get("qty") or 0)
        rate = decimal(row.get("rate") or 0)
        amount = cents(qty * rate)
        require(0 <= amount < 100_000_000_000 and (preview or amount > 0),
                "Enter a quantity and rate worth at least one cent per line")
        gross.append(amount)
    subtotal = sum(gross)
    inv = p["invoice"]
    mode = inv.get("discountType", "percent")
    require(mode in ("percent", "amount"), "Invalid discount type")
    d = decimal(inv.get("discount") or 0, 4 if mode == "percent" else 2)
    require(mode != "percent" or d <= 100, "Discount cannot exceed 100%")
    discount = cents(d) if mode == "amount" else cents(Decimal(subtotal) * d / 10000)
    require(not discount or discount < subtotal, "Discount must be less than the subtotal")
    shares = [discount * v // (subtotal or 1) for v in gross]
    order = sorted(range(len(lines)), key=lambda i: discount * gross[i] % (subtotal or 1), reverse=True)
    for i in order[:discount-sum(shares)]:
        shares[i] += 1
    net = [g - s for g, s in zip(gross, shares)]
    require(preview or min(net) > 0, "Discount leaves a line below one cent")
    taxable = sum(v for v, r in zip(net, lines) if r.get("taxable", True))
    tax_rate = decimal(p.get("taxRate") or 0)
    require(tax_rate <= 100, "Tax cannot exceed 100%")
    tax = cents(Decimal(taxable) * tax_rate / 10000)
    require(not tax_rate or p.get("currency") in (None, "", "USD"), "Foreign invoices cannot include tax")
    return dict(gross=gross, net=net, subtotal=subtotal, discount=discount, taxable=taxable,
                tax=tax, total=subtotal-discount+tax)


def normalize(c, p):
    """Move file bytes out of drafts, history and book snapshots."""
    inv = dict(p["invoice"])
    files = inv.get("files", [])
    require(len(files) <= 5, "Attach up to five files")
    inv["files"] = [file(c, f) for f in files]
    return dict(p, invoice=inv)


def prepare(c, p, who, replaces):
    inv = p["invoice"]
    amounts = price(p)
    terms = inv.get("terms", "custom")
    require(terms in (*TERMS, "custom"), "Invalid terms")
    if terms != "custom":
        require(date.fromisoformat(p["day"]) + timedelta(days=int(terms)) == date.fromisoformat(p["due"]),
                "Due date does not match terms")
    info = {k: text(inv.get(k, ""), n) for k,n in (
        ("number",80), ("email",254), ("billing",500), ("shipping",500),
        ("notes",2000), ("instructions",2000), ("reference",150))}
    info.update(terms=terms, files=inv.get("files",[]), customer=text(inv.get("billTo") or who["name"], 250, True),
                discountType=inv.get("discountType","percent"), discount=inv.get("discount",""),
                pricing=amounts, branding=settings(c))
    if not info["branding"].get("business"):
        info["branding"]["business"] = c.exec_driver_sql("SELECT name FROM company").scalar()
    if replaces:
        previous = json.loads(c.exec_driver_sql("SELECT detail FROM activity WHERE id=?", (replaces,)).scalar())
        info["branding"] = previous.get("invoice", {}).get("branding", info["branding"])
    items = []
    for row, value in zip(p["items"], amounts["net"]):
        require(row.get("unit", "Service") in ("Service","Item","Hour"), "Invalid unit")
        items.append(dict(account=local_id(row["account"]), description=text(row.get("description","")),
                          product=text(row.get("product",""),150), qty=str(row["qty"]), rate=str(row["rate"]),
                          taxable=bool(row.get("taxable", True)), unit=row.get("unit","Service"), amount=money(value)))
    return dict(p, items=items), info


def assign_number(c, info, suggested, replaces):
    used = {str(row[0]).casefold() for row in c.exec_driver_sql("""
      SELECT coalesce(nullif(json_extract(a.detail,'$.invoice.number'),''),
        nullif(json_extract(a.detail,'$.sourceRef'),''), CASE WHEN t.reference NOT LIKE 'Twenty-%'
        THEN nullif(t.reference,'') END,t.transaction_no)
      FROM activity a JOIN "transaction" t ON a.txn=t.id
      LEFT JOIN corrections co ON co.original=a.id
      WHERE a.kind='Invoice' AND a.id<>? AND co.original IS NULL""",(replaces or 0,))}
    if info["number"]:
        require(info["number"].casefold() not in used, "Invoice number already in use")
    else:
        while suggested.casefold() in used:
            suggested = f"INV-{int(suggested[4:])+1:05}"
        info["number"] = suggested
