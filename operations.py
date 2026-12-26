"""Single-user working books. Tryton books use a local checked projection."""

import tryton_engine as te
import calendar
import json
import credit_groups
import qbo_deposits
import source_forms
from migration_tools import catalog, connections, stock, fulfillment
import source_snapshots
import company_sources
import os
import sqlite3
import tempfile
import uuid
from collections import Counter, defaultdict
from contextlib import closing, contextmanager
from datetime import date, datetime, timedelta
from decimal import Decimal
from pathlib import Path

from sqlalchemy import URL, create_engine

import archive
import invoicing
import custom_fields as cf
import book
import workflows as w
from migration import calendar_day as day, cents, require
from preservation.fields import line_values
from relationships import (
    WORKING_PAYMENT, WORKING_TARGET as TARGET, local_id, save_applications,
)

PA = book.accounting()
from python_accounting.models import Assignment
from python_accounting.transactions import (
    CashPurchase,
    CashSale,
    ClientInvoice,
    ClientReceipt,
    SupplierBill,
    SupplierPayment,
)

DEFAULTS = {
    "Checking": "BANK",
    "Accounts receivable": "RECEIVABLE",
    "Equipment": "NON_CURRENT_ASSET",
    "Accounts payable": "PAYABLE",
    "Owner equity": "EQUITY",
    "Service revenue": "OPERATING_REVENUE",
    "Rent": "OPERATING_EXPENSE",
    "Supplies": "OPERATING_EXPENSE",
    "Software": "OPERATING_EXPENSE",
    "Professional fees": "OPERATING_EXPENSE",
}
TYPES = {
    "Invoice": ClientInvoice,
    "Bill": SupplierBill,
    "Receipt": ClientReceipt,
    "Payment": SupplierPayment,
    "Expense": CashPurchase,
    "Sale": CashSale,
}
PREFIX = {
    "Invoice": "INV",
    "Bill": "BILL",
    "Receipt": "RCPT",
    "Payment": "PAY",
    "Expense": "EXP",
    "Sale": "SALE",
    "Journal": "JE",
}
CONTROL = {
    "Invoice": "RECEIVABLE",
    "Receipt": "RECEIVABLE",
    "Bill": "PAYABLE",
    "Payment": "PAYABLE",
}
APPLICATIONS = TARGET | credit_groups.CREDIT_TARGET
PARTY = {
    "Invoice": "Customer",
    "Receipt": "Customer",
    "Bill": "Vendor",
    "Payment": "Vendor",
}
PERIODS = {
    "Monthly": 1,
    "Quarterly": 3,
    "Yearly": 12,
    "Weekly": 0,
    "Daily": -1,
    "Biweekly": -2,
    "Semiannual": 6,
}
SCHEMA = """
CREATE TABLE company (name TEXT, sample INTEGER, source TEXT, version INTEGER DEFAULT 0);
CREATE TABLE contacts (id INTEGER PRIMARY KEY, kind TEXT, name TEXT COLLATE NOCASE,
    email TEXT, address TEXT, phone TEXT DEFAULT '', UNIQUE(kind,name));
CREATE TABLE activity (id INTEGER PRIMARY KEY, txn INTEGER UNIQUE REFERENCES "transaction"(id),
    kind TEXT, contact INTEGER REFERENCES contacts(id), due TEXT, detail TEXT, imported INTEGER DEFAULT 0);
CREATE TABLE applied (payment INTEGER REFERENCES activity, document INTEGER REFERENCES activity,
    amount INTEGER CHECK(amount>0),day TEXT);
CREATE TABLE drafts (id INTEGER PRIMARY KEY, payload TEXT);
CREATE TABLE schedules (id INTEGER PRIMARY KEY, frequency TEXT, anchor TEXT, next_day TEXT,
    payload TEXT, active INTEGER DEFAULT 1, last_posted TEXT);
CREATE TABLE statements (id INTEGER PRIMARY KEY, account INTEGER REFERENCES account, day TEXT,
    opening INTEGER, closing INTEGER, UNIQUE(account,day));
CREATE TABLE cleared (statement INTEGER REFERENCES statements, account INTEGER, txn INTEGER,
    PRIMARY KEY(account,txn));
CREATE TABLE actions (request TEXT PRIMARY KEY, payload TEXT, result TEXT);
"""


def text(x, limit=200, optional=False):
    require(
        isinstance(x, str) and (optional or x.strip()) and len(x) <= limit,
        "Enter valid text",
    )
    return x.strip()


def money(x, positive=True):
    n = cents(str(x))
    require(
        abs(n) < 100_000_000_000 and (not positive or n > 0),
        "Enter a valid amount within the supported range",
    )
    return n


def data(conn, sql, *args):
    return [dict(r) for r in conn.exec_driver_sql(sql, tuple(args)).mappings()]


def one(conn, sql, *args):
    result = data(conn, sql, *args)
    require(len(result) == 1, "Record missing or ambiguous")
    return result[0]


def chart(conn):
    return {
        r["id"]: r
        for r in data(
            conn,
            """SELECT a.id,a.account_type role,a.account_code code,
        m.original_name name FROM account a JOIN archive_accounts m ON a.id=m.account_id ORDER BY a.account_code""",
        )
    }


@contextmanager
def transaction(path, writing):
    require(path.is_file(), "Unknown book")
    engine = create_engine(URL.create("sqlite", database=str(path)))
    try:
        with engine.connect() as conn:
            conn.exec_driver_sql("PRAGMA foreign_keys=ON")
            conn.exec_driver_sql("BEGIN IMMEDIATE" if writing else "BEGIN")
            try:
                if te.exists(conn):
                    with te.coordinate(conn, path, writing):
                        if writing:
                            w.install(conn)
                            invoicing.install(conn)
                            cf.install(conn)
                        yield conn, None
                    return
                if writing:
                    w.install(conn)
                    invoicing.install(conn)
                    cf.install(conn)
                with PA.get_session(conn) as session:
                    session.expire_on_commit = True
                    session.entity = session.query(PA.Entity).one()
                    yield conn, session
                conn.commit()
            except BaseException:
                conn.rollback()
                raise
    finally:
        engine.dispose()


def contact(conn, p, *, imported=False):
    kind = p["kind"]
    require(kind in ("Customer", "Vendor") or (imported and kind == "Contact"), "Invalid contact type")
    values = (
        text(p["name"]),
        text(p.get("email", ""), 254, True),
        text(p.get("address", ""), 500, True),
    )
    if p.get("id"):
        changed = conn.exec_driver_sql(
            "UPDATE contacts SET name=?,email=?,address=? WHERE id=? AND kind=?",
            (*values, p["id"], kind),
        )
        require(changed.rowcount == 1, "Contact not found")
        return p["id"]
    contact_id = conn.exec_driver_sql(
        "INSERT INTO contacts(kind,name,email,address) VALUES(?,?,?,?)", (kind, *values)
    ).lastrowid
    if p.get("crm_id"):
        require(p["crm_source"] in ("people", "companies"), "Invalid CRM source")
        source_id = str(uuid.UUID(p["crm_id"]))
        link_party(conn, contact_id, kind, p["crm_source"], source_id)
    return contact_id


def link_party(conn, contact_id, kind, source, uid):
    # The same Twenty identity can buy and sell. A book needs one role per side.
    columns = conn.exec_driver_sql("PRAGMA table_info(crm_contacts)").fetchall()
    legacy = columns and "role" not in [r[1] for r in columns]
    if legacy:
        conn.exec_driver_sql("ALTER TABLE crm_contacts RENAME TO crm_contacts_v1")
    conn.exec_driver_sql("""CREATE TABLE IF NOT EXISTS crm_contacts (
        contact INTEGER PRIMARY KEY REFERENCES contacts(id),crm_source TEXT NOT NULL,
        crm_id TEXT NOT NULL, role TEXT NOT NULL, UNIQUE(crm_source,crm_id,role))""")
    if legacy:
        conn.exec_driver_sql("""INSERT INTO crm_contacts
        SELECT l.contact,l.crm_source,l.crm_id,c.kind FROM crm_contacts_v1 l
        JOIN contacts c ON c.id=l.contact""")
        conn.exec_driver_sql("DROP TABLE crm_contacts_v1")
    conn.exec_driver_sql(
        "INSERT INTO crm_contacts VALUES(?,?,?,?)", (contact_id, source, uid, kind)
    )


def resolve_party(conn, p, party):
    key = p.get("contact")
    if not isinstance(key, str) or not key.startswith("crm:"):
        return p
    require(
        p.get("op") in {"draft", "post", "job", "correct", "linkParty", "editDocument"},
        "Invalid directory operation",
    )
    require(
        bool(party) and key == f"crm:{party['source']}:{party['uid']}",
        "Choose a current OwnBook record",
    )
    if p["op"] == "linkParty":
        key = local_id(p.get("id"))
        target = next((c for c in contact_list(conn) if c["id"] == key), None)
        require(target and not target.get("crm_id"), "Choose an unlinked book record")
        link_party(conn, target["id"], target["kind"], party["source"], party["uid"])
        return dict(p, contact=target["id"])
    kind = (
        "Customer"
        if p.get("kind") in ("Invoice", "Sale", "Receipt") or p["op"] == "job"
        else "Vendor"
    )
    for row in contact_list(conn):
        if (
            row["kind"] == kind
            and row.get("crm_source") == party["source"]
            and row.get("crm_id") == party["uid"]
        ):
            return dict(p, contact=row["id"])
    name = party["name"].strip()
    if any(
        c["kind"] == kind and c["name"].casefold() == name.casefold()
        for c in contact_list(conn)
    ):
        name = name[:154] + " · " + party["uid"]
    contact_id = contact(
        conn,
        dict(
            name=name,
            kind=kind,
            crm_id=party["uid"],
            crm_source=party["source"],
            email=party.get("email", ""),
            address=party.get("address", ""),
        ),
    )
    return dict(p, contact=contact_id)


def contact_list(conn):
    if data(
        conn, "SELECT 1 FROM sqlite_master WHERE type='table' AND name='crm_contacts'"
    ):
        return data(
            conn,
            "SELECT c.*, l.crm_source, l.crm_id FROM contacts c LEFT JOIN crm_contacts l ON c.id=l.contact ORDER BY c.name",
        )
    return data(conn, "SELECT * FROM contacts ORDER BY name")


def account(conn, s, p):
    role = p["role"]
    require(role in book.ROOTS, "Unknown account type")
    name = text(p["name"])
    existing = chart(conn)
    require(
        p.get("id")
        or role not in ("RECEIVABLE", "PAYABLE")
        or all(a["role"] != role for a in existing.values()),
        "A control account already exists",
    )
    require(
        not any(
            a["name"].casefold() == name.casefold()
            for a in existing.values()
            if a["id"] != p.get("id")
        ),
        "Account already exists",
    )
    if s is None:
        return te.account(conn, name, role, local_id(p["id"]) if p.get("id") else None)
    if p.get("id"):
        a = s.get(PA.Account, local_id(p["id"]))
        require(
            a and a.account_type.name == role, "Cannot change a posted account type"
        )
        a.name = name
        conn.exec_driver_sql(
            "UPDATE archive_accounts SET original_name=? WHERE account_id=?",
            (name, a.id),
        )
    else:
        a = PA.Account(
            entity_id=s.entity.id,
            currency_id=s.entity.currency_id,
            name=name,
            account_type=PA.Account.AccountType[role],
        )
        s.add(a)
        s.flush()
        conn.exec_driver_sql("INSERT INTO archive_accounts VALUES(?,?)", (a.id, name))
    s.commit()
    return a.id


def initialize(folder, name, sample=False, source=None, *, verification=None,
               preview=False, workspace_id: uuid.UUID | None = None):
    """For an import, rebuild a verified book in staging. Never edit the archive."""
    name = text(name)
    folder.mkdir(parents=True, exist_ok=True)
    key = (workspace_id or uuid.uuid4()).hex
    native = te.uses_native_writer(folder)
    if native and not preview:
        te.cluster.require_book_space(folder)
    with tempfile.TemporaryDirectory(dir=folder) as temp:
        path = Path(temp) / "working.sqlite"
        if source:
            db, snapshot, roles = source
            db_source = db
            controls, rows = archive.read(db, snapshot)
            from import_review import enrich

            if "xero" in controls:
                require(roles == controls["xero"]["roles"], "Xero account mapping changed")
            originals = enrich(db, controls)
            if native:
                te.initialize(path, snapshot, roles, controls, rows)
            else:
                book.build(db, snapshot, roles, path, True)
        elif native:
            te.initialize(path, "local-" + key, DEFAULTS, {"movement": DEFAULTS}, [])
        else:
            book.write_book(path, "local-" + key, {"company": name}, DEFAULTS, {})
        with closing(sqlite3.connect(path)) as db, db:
            db.executescript(SCHEMA)
            if source:
                company_sources.bind(db, db_source, controls)
            if native:
                te.bind(db, key, preview)
            db.execute(
                "INSERT INTO company VALUES(?,?,?,0)",
                (name, int(sample), source[1] if source else None),
            )
        with transaction(path, True) as (conn, s):
            if source:
                if s is not None:
                    s.entity.name = name
                    s.commit()
                seed_import(conn, s, controls, rows, originals, db_source)
            elif sample:
                seed(conn, s)
        if source:
            # Reject unsupported subledgers before making a working copy visible.
            result = check(path, initial=(controls, rows, originals))
            if verification is not None:
                verification.update(result)
        os.link(path, folder / (key + ".sqlite"))
    return key


def import_products(conn, products, record, stock_ids=(), fields=None, *, revised=False):
    if products:
        invoicing.install(conn)
        accounts = chart(conn)
        by_source = dict(
            conn.exec_driver_sql(
                "SELECT source_id,local_id FROM source_directory WHERE kind='Account'"
            ).all()
        )
        from preservation.directory import product_labels
        labels = product_labels(products) if revised else {}
        for uid, obj in products.items():
            if obj.get("Id") in stock_ids:
                record("Item", obj, None, "Opening inventory. Review in Sales & expenses.")
                continue
            payload = dict(
                name=labels.get(uid) or obj.get("FullyQualifiedName") or obj.get("Name"),
                account=by_source.get((obj.get("IncomeAccountRef") or {}).get("value")),
                rate=str(obj.get("UnitPrice", "")),
                description=obj.get("Description") or "",
                taxable=obj.get("Taxable", False),
                sku=obj.get("Sku"), salesTaxCode=obj.get("SalesTaxCode"),
                unit="Service" if obj.get("Type") == "Service" else "Item",
            )
            if (
                obj.get("Active") is False
                or not payload["account"]
                or obj.get("Type") not in ("Service", "NonInventory")
                or not payload["name"]
                or conn.exec_driver_sql(
                    "SELECT 1 FROM invoice_products WHERE name=?", (payload["name"],)
                ).first()
            ):
                record(
                    "Item",
                    obj,
                    None,
                    "Archive only. Review item type, account, name or status",
                )
                continue
            try:
                local = invoicing.product(conn, payload, accounts, imported=True)
            except (ValueError, KeyError, TypeError, ArithmeticError):
                record("Item", obj, None, "Review income account or price")
            else:
                record("Item", obj, local)
                if fields and (extra := fields.read("Item", obj)):
                    conn.exec_driver_sql(
                        "UPDATE invoice_products SET data=json_set(data,'$.custom',json(?)) WHERE id=?",
                        (json.dumps(extra), local),
                    )


def seed_import(conn, s, controls, rows, originals, db_source):
    from import_review import copy_documents, original_lines
    from qbo_inventory import sale_proof, sale_summary
    from source_categories import transaction_categories
    from qbo_migration import ROLES, TXNS

    source_files = copy_documents(db_source, controls, conn)
    from preservation.reconciliation import copy_attachments
    copy_attachments(db_source, controls, conn, originals, source_files)
    for role in ("RECEIVABLE", "PAYABLE"):
        require(
            sum(a["role"] == role for a in chart(conn).values()) <= 1,
            f"Working books currently support only one {role} account",
        )
    parties = {}
    items = defaultdict(list)
    for row in rows:
        items[row[1]].append(row)
    fields = cf.ImportFields(conn, originals.get("_fieldLabels"))
    conn.exec_driver_sql("""CREATE TABLE source_contact_fields (
        contact INTEGER PRIMARY KEY REFERENCES contacts(id), payload TEXT NOT NULL)""")
    contact_fields = {}
    account_ids = {a["name"]: k for k, a in chart(conn).items()}
    conn.exec_driver_sql("""CREATE TABLE source_directory (
        kind TEXT, source_id TEXT, local_id INTEGER, active INTEGER, note TEXT,
        PRIMARY KEY(kind,source_id))""")

    def record(kind, obj, local, note=""):
        conn.exec_driver_sql(
            "INSERT INTO source_directory VALUES(?,?,?,?,?)",
            (kind, obj["Id"], local, int(obj.get("Active") is not False), note),
        )

    for entity in ("Customer", "Vendor", "Contact"):
        for uid, obj in originals.get(entity, {}).items():
            addr = obj.get("BillAddr") or {}
            address = ", ".join(
                str(addr[k])
                for k in (
                    "Line1",
                    "Line2",
                    "Line3",
                    "Line4",
                    "Line5",
                    "City",
                    "CountrySubDivisionCode",
                    "PostalCode",
                    "Country",
                )
                if addr.get(k)
            )
            name = (obj.get("DisplayName") or "").strip()
            if not name:
                record(entity, obj, None, "Missing display name")
                continue
            if obj.get("Active") is False:
                name += " (inactive)"
            if (
                len(name) > 200
                or conn.exec_driver_sql(
                    "SELECT 1 FROM contacts WHERE kind=? AND name=?", (entity, name)
                ).first()
            ):
                name = name[:150] + (" [Xero " if "xero" in controls else " [QBO ") + uid + "]"
            local = contact(
                conn,
                dict(
                    kind=entity,
                    name=name,
                    address=address[:500],
                    email=((obj.get("PrimaryEmailAddr") or {}).get("Address") or "")[
                        :254
                    ],
                ), imported=True,
            )
            if number := (obj.get("PrimaryPhone") or {}).get("FreeFormNumber"):
                conn.exec_driver_sql("UPDATE contacts SET phone=? WHERE id=?", (number, local))
            parties[entity, uid] = local
            record(entity, obj, local)
            if extra := fields.read(entity, obj):
                contact_fields[entity, uid] = extra
                conn.exec_driver_sql(
                    "INSERT INTO source_contact_fields VALUES(?,?)", (local, json.dumps(extra))
                )
    for raw in originals.get("Account", {}).values():
        key = account_ids.get((raw.get("FullyQualifiedName") or raw["Name"]).strip())
        name = (raw.get("FullyQualifiedName") or raw["Name"]).strip()
        role = ROLES.get(raw.get("AccountType"))
        if (
            not key
            and role
            and role not in ("PAYABLE", "RECEIVABLE")
            and raw.get("Active") is not False
            and name
            and len(name) <= 200
            and name.casefold() not in {n.casefold() for n in account_ids}
        ):
            key = account(conn, s, dict(name=name, role=role))
            account_ids[name] = key
        record("Account", raw, key, "" if key else "Unmapped or inactive account")
        if key and (extra := fields.read("Account", raw)):
            cf.save_account(conn, key, extra)
    if projection := controls.get("fiscalProjection"):
        retained = account_ids.get(projection["account"])
        require(retained, "Missing retained earnings account")
        conn.exec_driver_sql("CREATE TABLE fiscal_projection(retained INTEGER REFERENCES account(id), month INTEGER)")
        conn.exec_driver_sql("INSERT INTO fiscal_projection VALUES(?,?)", (retained, projection["month"]))
    stock_ids = {r["id"] for r in (originals.get("_stock") or {}).get("rows", [])}
    import_products(conn, originals.get("Item"), record, stock_ids, fields, revised=controls.get("manualAudit") == 2)
    product_links = dict(conn.exec_driver_sql(
        "SELECT source_id, local_id FROM source_directory WHERE kind='Item' AND local_id IS NOT NULL").all())
    source_snapshots.seed_stock(conn, originals)
    source_snapshots.seed_workforce(conn, originals)
    activities = {}
    docs = controls.get("documents", {})
    inventory = controls.get("qbo", {}).get("inventory", {})
    raw_by_id = {
        uid: (kind, obj)
        for kind, group in originals.items()
        if kind in TXNS or kind == "InventoryAdjustment"
        for uid, obj in group.items()
        if uid in items
        and obj.get("TxnDate") == items[uid][0][2]
        and kind == items[uid][0][3]
    }
    for t in data(
        conn, 'SELECT id, transaction_no num,narration kind FROM "transaction"'
    ):
        uid = t["num"]
        d = docs.get(uid)
        entity, raw = raw_by_id.get(uid, (None, {}))
        person = None
        kind = "Imported"
        if d:
            kind = WORKING_PAYMENT.get(d["kind"], d["kind"])
            code = (
                PARTY.get(kind, "Customer" if kind == "CreditMemo" else "Vendor"),
                d["party_id"],
            )
            if code not in parties:
                source = originals.get(code[0], {}).get(code[1], {})
                addr = source.get("BillAddr") or {}
                address = ", ".join(
                    str(addr[k])
                    for k in (
                        "Line1",
                        "Line2",
                        "Line3",
                        "Line4",
                        "Line5",
                        "City",
                        "CountrySubDivisionCode",
                        "PostalCode",
                        "Country",
                    )
                    if addr.get(k)
                )
                parties[code] = contact(
                    conn,
                    {
                        "kind": code[0],
                        "name": d["party"],
                        "email": (source.get("PrimaryEmailAddr") or {}).get("Address")
                        or "",
                        "address": address[:500],
                    },
                )
            person = parties[code]
        detail = {
            "description": raw.get("PrivateNote") or items[uid][0][6] or t["kind"],
            "sourceEntity": entity,
            "sourceId": uid,
            "sourceRef": raw.get("DocNumber") or raw.get("PaymentRefNum") or "",
            "items": [
                {
                    "description": r[6] or r[7],
                    "amount": str(Decimal(r[8] + r[9]).scaleb(-2)),
                }
                for r in items[uid]
                if (r[9] if kind == "Invoice" else r[8])
            ],
        }
        for field, key_name in (("Prepayment", "prepayment"), ("RevisionOf", "revisionOf"),
                                ("SourcePaymentID", "sourcePaymentId")):
            if field in raw:
                detail[key_name] = raw[field]
        if entity == "JournalEntry" and "xero" in controls and raw.get("CashSource"):
            detail["cashSource"] = raw["CashSource"]
        movement = inventory.get("movements", {}).get(uid)
        if movement:
            detail.update(
                sourceEntity=movement["kind"],
                sourceRef=movement["reference"],
                inventoryMovement=movement,
                sourceLines=raw.get("Line", []),
            )
        deposit = controls.get("qbo", {}).get("deposits", {}).get(uid)
        if deposit:
            detail["deposit"] = qbo_deposits.local(deposit, account_ids)
            detail["items"] = []
            detail["sourceLines"] = raw.get("Line", [])
        proof = sale_proof(controls, uid)
        if proof:
            # Never include the COGS pair in customer-facing fallback lines.
            detail["items"] = sale_summary(proof)
            detail["inventorySale" if cents(proof["cost"]) else "discountSale"] = {
                **({"discounts": [[account_ids[name], amount] for name, amount in proof["discounts"]]}
                   if proof.get("discounts") else {}),
                **{k:v for k,v in proof.items() if k != "discounts"},
                **{
                    side: [account_ids[name] for name in proof[side]]
                    for side in ("assets", "expenses")
                },
            }
        if entity in (
            "Invoice",
            "Bill",
            "SalesReceipt",
            "CreditMemo",
            "VendorCredit",
            "Purchase",
            "RefundReceipt",
        ):
            detail["sourceLines"] = raw.get("Line", [])
            if controls.get("manualAudit") == 2 and entity in ("Invoice", "Bill", "CreditMemo", "VendorCredit"):
                detail["sourceProvider"] = "Xero" if "xero" in controls else "QuickBooks"
                detail["sourceInvoiceId"] = raw.get("SourceInvoiceID") or uid
            if "xero" in controls and raw.get("Line"):
                from xero_files.document_lines import display_items
                detail["sourceProvider"] = "Xero"
                detail["sourceInvoiceId"] = raw.get("SourceInvoiceID") or uid
                for line in detail["sourceLines"]:
                    if line.get("CustomField"):
                        line["OwnBookFields"] = fields.read(entity, line)
                original = display_items(raw["Line"], raw["TotalAmt"])
                if controls.get("manualAudit") == 2:
                    for item, line in zip(original, raw["Line"]):
                        if line.get("SourceItemID") in product_links:
                            item["product"] = product_links[line["SourceItemID"]]
            else:
                original = original_lines(raw)
            if original:
                detail["items"] = original
            elif raw.get("Line"):
                detail["postingSummary"] = True
            detail["sourceLinks"] = raw.get("LinkedTxn", [])
        if person is None:
            for party in ("Customer", "Vendor"):
                ref = (raw.get(party + "Ref") or {}).get("value")
                if (party, ref) in parties:
                    person = parties[party, ref]
                    break
        if d and d.get("reportSettlement"):
            detail["reportSettlement"] = d["reportSettlement"]
        if d and d.get("balanceSource"):
            detail["creditBalanceSource"] = d["balanceSource"]
        if categories := transaction_categories(raw, originals):
            detail["sourceCategories"] = categories
        if source_files.get((entity, uid)):
            detail["sourceFiles"] = source_files[entity, uid]
        # Keep payment and journal line fields attached to their source lines too.
        if "sourceLines" not in detail and line_values(raw.get("Line")):
            detail["sourceLines"] = raw["Line"]
        if raw.get("ReportFieldLines"):
            detail["reportRows"] = []
            for line in raw["ReportFieldLines"]:
                detail["reportRows"].append(dict(
                    file=line["file"], row=line["row"], rowId=line["rowId"],
                    source=line["source"], sheet=line["sheet"], fields=fields.read(entity, line)))
        if raw.get("JournalFieldLines"):
            detail["journalFieldLines"] = raw["JournalFieldLines"]
            for line in detail["journalFieldLines"]:
                if line.get("CustomField"):
                    line["OwnBookFields"] = fields.read("JournalEntry", line)
        if extra := fields.read(entity, raw):
            detail["custom"] = extra
        if d and (source_fields := contact_fields.get((code[0], code[1]))):
            detail["partyFields"] = source_fields
        activities[uid] = conn.exec_driver_sql(
            "INSERT INTO activity(txn,kind,contact,detail,imported,due) VALUES(?,?,?,?,1,?)",
            (
                t["id"],
                kind,
                person,
                json.dumps(detail),
                raw.get("DueDate") if kind in ("Invoice", "Bill") else None,
            ),
        ).lastrowid
    if controls.get("manualDetails"):
        from preservation.bank_history import seed as seed_bank_history
        seed_bank_history(conn, controls, account_ids, activities)
    source_forms.seed(
        conn,
        originals,
        parties,
        {
            (raw_by_id[uid][0], uid): activity
            for uid, activity in activities.items()
            if uid in raw_by_id
        },
        source_files,
        chart(conn),
    )
    for key, d in docs.items():
        if links := d.get("applied"):
            save_applications(
                conn, activities[key],
                [(activities[link["target"]], cents(link["amount"])) for link in links],
                items[key][0][2],
            )
    for role in (
        "BANK",
        "RECEIVABLE",
        "PAYABLE",
        "OPERATING_REVENUE",
        "OPERATING_EXPENSE",
        "EQUITY",
    ):
        if not any(a["role"] == role for a in chart(conn).values()):
            account(
                conn,
                s,
                {
                    "role": role,
                    "name": next(n for n, r in DEFAULTS.items() if r == role),
                },
            )


def deal_id(row):
    if row.get("kind") != "Invoice" or row.get("imported"):
        return None
    explicit = row.get("opportunityId") or row.get("detail", {}).get("opportunityId")
    if explicit:
        return explicit
    ref = row.get("ref") or ""
    if ref.startswith("Twenty-"):
        try:
            return str(uuid.UUID(ref[7:]))
        except ValueError:
            pass
    return None


def local_items(kind, items):
    """Ignore the old editor's single unused row. Never filter source lines."""
    if (kind in TARGET or kind == "Journal") and isinstance(items, list) and len(items) == 1:
        line = items[0]
        if isinstance(line, dict) and line.keys() == {"account", "amount"} and line["amount"] == "":
            return []
    return items


def register(conn):
    acts = data(
        conn,
        """SELECT a.id,a.txn,a.kind,a.contact,a.due,a.detail,a.imported,
        t.transaction_no num,t.reference ref,substr(t.transaction_date,1,10) day,
        c.name party FROM activity a JOIN "transaction" t ON t.id=a.txn
        LEFT JOIN contacts c ON c.id=a.contact ORDER BY t.transaction_date DESC,a.id DESC""",
    )
    by_id = {a["id"]: a for a in acts}
    by_txn = {a["txn"]: a for a in acts}
    for a in acts:
        detail = json.loads(a["detail"])
        if not a["imported"] and "items" in detail:
            detail["items"] = local_items(a["kind"], detail["items"])
        a.update(
            lines=[],
            links=[],
            total=0,
            balance=0,
            cleared=[],
            detail=detail,
        )
    for row in data(
        conn,
        "SELECT transaction_id txn,post_account_id account,entry_type side,amount FROM ledger ORDER BY id",
    ):
        a = by_txn[row["txn"]]
        amount = Decimal(str(row["amount"])) * 100
        require(amount == int(amount) and amount > 0, "Invalid posted amount")
        value = int(amount) * (1 if row["side"] == "DEBIT" else -1)
        a["lines"].append({"account": row["account"], "value": value})
        if value > 0:
            a["total"] += value
    for a in acts:
        require(
            a["total"] and sum(r["value"] for r in a["lines"]) == 0, "Unbalanced ledger"
        )
        if proof := a["detail"].get("inventorySale") or a["detail"].get("discountSale"):
            from qbo_inventory import verify_sale

            require(
                a["imported"] and proof["kind"] == a["detail"]["sourceEntity"],
                "Unexpected inventory proof",
            )
            a["total"] = verify_sale(
                a["num"], proof, [(l["account"], l["value"]) for l in a["lines"]]
            )
        if a["kind"] in CONTROL or a["kind"] in credit_groups.CREDIT_TARGET:
            a["balance"] = a["total"]
    for a in acts:
        if a["detail"].get("bookAmount"):
            a["balance"] = a["detail"]["bookAmount"]
            a["total"] = a["detail"]["fxCash"]
    qbo_deposits.connect(acts)
    w.decorate(conn, by_id)
    for a in acts:
        if previous := a["detail"].get("replaces"):
            by_id[previous]["replacedBy"] = a["id"]
    from qbo_files.settlements import decorate as report_settlements
    report_settlements(acts)
    credit_groups.decorate(conn, acts)
    for r in data(conn, "SELECT * FROM applied ORDER BY day,rowid"):
        if by_id[r["payment"]].get("correction"):
            # Keep the paid capital portion for cash-flow reports before and after reversal.
            by_id[r["document"]].setdefault("pastLinks", []).append(
                {
                    "id": r["payment"],
                    "amount": r["amount"],
                    "day": r["day"],
                    "offset": by_id[r["payment"]]["offset"],
                }
            )
            continue
        for src, dst in [("payment", "document"), ("document", "payment")]:
            a = by_id[r[src]]
            b = by_id[r[dst]]
            a["balance"] -= r["amount"]
            require(
                a["balance"] >= 0
                and a["contact"] == b["contact"]
                and (
                    APPLICATIONS.get(a["kind"]) == b["kind"]
                    if src == "payment"
                    else APPLICATIONS.get(b["kind"]) == a["kind"]
                ),
                "Invalid document allocation",
            )
            a["links"].append(
                {
                    "id": b["id"],
                    "num": b["num"],
                    "amount": r["amount"],
                    "day": r["day"],
                    **(
                        {"label": "Credit applied"}
                        if by_id[r["payment"]]["kind"] in credit_groups.CREDIT_TARGET
                        else {}
                    ),
                }
            )
    for a in acts:
        if a["detail"].get("foreignTotal"):
            a["foreignRemaining"] = (
                0
                if a.get("correction")
                else a["detail"]["foreignTotal"]
                - sum(by_id[l["id"]]["detail"]["foreignPaid"] for l in a["links"])
            )
    for r in data(conn, "SELECT c.*,s.day FROM cleared c JOIN statements s ON s.id=c.statement"):
        act = by_txn[r["txn"]]
        act["cleared"].append(r["account"])
        act.setdefault("clearedOn", {})[r["account"]] = r["day"]
    for a in acts:
        if deal_id(a):
            a["opportunityId"] = deal_id(a)
            a["dealLinks"] = a["detail"].get("dealLinks", {})
    for a in acts:
        if (
            a["kind"] == "Receipt"
            and a["links"]
            and not a["balance"]
            and all("id" in l for l in a["links"])
        ):
            invoices = [by_id[l["id"]] for l in a["links"]]
            ids = {doc.get("opportunityId") for doc in invoices}
            if len(ids) == 1 and None not in ids:
                a["opportunityId"] = invoices[0]["opportunityId"]
                a["dealLinks"] = invoices[0]["dealLinks"]
    return acts


def apply(conn, s, payment, allocations, when):
    acts = {a["id"]: a for a in register(conn)}
    payment = local_id(payment)
    require(payment in acts, "Choose an existing payment")
    pay = acts[payment]
    require(pay["kind"] in APPLICATIONS and pay["day"] <= when, "Check payment date")
    require(isinstance(allocations, list) and allocations, "Select an outstanding document")
    targets = []
    for link in allocations:
        require(isinstance(link, dict) and "amount" in link, "Check payment allocation")
        target = local_id(link.get("id"))
        require(target in acts, "Choose an existing document")
        doc = acts[target]
        require(
            not doc["detail"].get("foreignTotal")
            or pay["detail"].get("fxDocument") == doc["id"],
            "Settle this foreign document from its detail screen",
        )
        amount = money(link["amount"])
        require(
            doc["day"] <= when
            and doc["kind"] == APPLICATIONS[pay["kind"]]
            and doc["contact"] == pay["contact"],
            "Wrong party, date or document type",
        )
        require(
            amount <= min(doc["balance"], pay["balance"]),
            "Amount exceeds the available balance",
        )
        pay["balance"] -= amount
        doc["balance"] -= amount
        if s is not None and not (
            doc["imported"]
            or pay["imported"]
            or doc["detail"].get("journal")
            or pay["detail"].get("journal")
        ):
            s.add(
                Assignment(
                    entity_id=s.entity.id,
                    transaction_id=pay["txn"],
                    assigned_id=doc["txn"],
                    assigned_type=TYPES[doc["kind"]].__name__,
                    assignment_date=datetime.fromisoformat(when).replace(hour=12),
                    amount=Decimal(amount).scaleb(-2),
                )
            )
            s.commit()
        targets.append((target, amount))
    save_applications(conn, payment, targets, when)
    return payment


def post(conn, s, p, *, internal=None, replaces=None):
    kind = p["kind"]
    when = date.fromisoformat(p["day"])
    require(p["day"] == when.isoformat(), "Use a calendar date")
    dt = datetime.combine(when, datetime.min.time()).replace(hour=12)
    ref = text(p.get("ref", ""), 150, True)
    notes = text(p.get("description", ""), 500, True) or kind
    person = local_id(p["contact"]) if p.get("contact") else None
    if kind in PARTY or person:
        who = one(conn, "SELECT * FROM contacts WHERE id=?", person)
        require(
            who["kind"] == PARTY.get(kind, "Customer" if kind == "Sale" else "Vendor"),
            "Wrong contact type",
        )
    due = None
    if kind in ("Invoice", "Bill"):
        due = day(p["due"])
        require(due >= p["day"], "Due date is before the document date")
        if ref:
            require(
                not data(
                    conn,
                    """SELECT 1 FROM activity a JOIN "transaction" t ON t.id=a.txn
                 WHERE a.contact=? AND a.kind=? AND t.reference=?
                   AND a.id<>?
                   AND NOT EXISTS (SELECT 1 FROM activity revision
                     WHERE json_extract(revision.detail,'$.replaces')=a.id)""",
                    person,
                    kind,
                    ref,
                    replaces or 0,
                ),
                "Duplicate document reference",
            )
    invoice = None
    if kind == "Invoice" and "invoice" in p:
        p, invoice = invoicing.prepare(conn, p, who, replaces)
    fx = {}
    if p.get("currency") and p["currency"] != "USD":
        p, fx = w.foreign_document(p)
    detail = w.prepare(
        conn,
        s,
        p,
        when,
        person,
        taxable=invoice["pricing"]["taxable"] if invoice else None,
    )
    detail.update(fx)
    if kind == "Invoice" and p.get("opportunityId"):
        detail.update(opportunityId=p["opportunityId"], dealLinks=p["dealLinks"])
    if extra := cf.values(
        conn, p, internal=internal is not None and "fxDocument" not in internal
    ):
        detail["custom"] = extra
    if replaces is not None:
        detail["replaces"] = replaces
    if internal:
        detail.update(internal)
    accounts = chart(conn)

    managed = {
        r["account"]
        for r in data(
            conn, "SELECT account FROM holdings UNION SELECT account FROM loans"
        )
    }

    def valid(i, roles):
        require(
            i not in managed or (internal or {}).get("managed") in ("loan", "trade"),
            "Use the loan or portfolio workflow for managed accounts",
        )
        require(
            i in accounts and accounts[i]["role"] in roles,
            "Invalid account for this entry",
        )
        return i

    seq = one(conn, "SELECT coalesce(max(id),0)+1 n FROM activity")["n"]
    num = f"{PREFIX[kind]}-{seq:05}"
    while data(conn, 'SELECT 1 FROM "transaction" WHERE transaction_no=?', num):
        seq += 1
        num = f"{PREFIX[kind]}-{seq:05}"
    if invoice:
        invoicing.assign_number(conn, invoice, num, replaces)
        detail["invoice"] = invoice
        detail["taxRate"] = p.get("taxRate") or ""
        require(
            detail.get("tax", 0) == invoice["pricing"]["tax"], "Invoice tax mismatch"
        )
    expected = Counter()
    if kind != "Journal":
        if kind in CONTROL:
            candidates = [i for i, a in accounts.items() if a["role"] == CONTROL[kind]]
            require(
                len(candidates) == 1,
                "A single receivable and payable control account is required",
            )
            main = candidates[0]
        else:
            main = valid(local_id(p["bank"]), {"BANK"})
        permitted = (
            {"BANK"}
            if kind in TARGET
            else {"OPERATING_REVENUE"}
            if kind in ("Invoice", "Sale")
            else {a.name for a in PA.Account.purchasables}
        )
    if s is None or kind == "Journal" or detail.get("journal"):
        entries = (
            p["lines"]
            if kind == "Journal"
            else w.journal_lines(p, detail, accounts, main, permitted)
        )
        rows = []
        for n, item in enumerate(entries):
            acc = valid(
                local_id(item["account"]),
                set(book.ROOTS)
                if internal is not None or kind != "Journal"
                else set(book.ROOTS) - {"RECEIVABLE", "PAYABLE"},
            )
            dr, cr = (
                money(item.get("debit") or "0", False),
                money(item.get("credit") or "0", False),
            )
            require(
                min(dr, cr) == 0 and max(dr, cr) > 0,
                "Enter either debit or credit on each line",
            )
            expected[acc, bool(cr)] += dr + cr
            rows.append(
                (n, num, p["day"], notes, ref, "", notes, accounts[acc]["name"], dr, cr)
            )
        require(
            len(rows) >= 2 and sum(r[8] - r[9] for r in rows) == 0,
            "Debits and credits must match",
        )
        ids = {a["name"]: i for i, a in accounts.items()}
        if s is None:
            te.stage(conn, rows, ids)
        else:
            book.post(PA, s, s.entity.id, ids, rows)
            s.commit()
        txn = one(conn, 'SELECT id FROM "transaction" WHERE transaction_no=?', num)[
            "id"
        ]
    else:
        t = TYPES[kind](
            entity_id=s.entity.id,
            transaction_date=dt,
            transaction_no=num,
            reference=ref,
            narration=notes,
            account_id=main,
        )
        s.add(t)
        s.flush()
        lines = p.get("items", [])
        if kind in TARGET:
            lines = [
                {"account": p["bank"], "amount": p["amount"], "description": notes}
            ]
        require(0 < len(lines) <= 100, "Provide 1 to 100 items")
        for line in lines:
            acc = valid(local_id(line["account"]), permitted)
            amount = money(line["amount"])
            item = PA.LineItem(
                entity_id=s.entity.id,
                account_id=acc,
                amount=Decimal(amount).scaleb(-2),
                quantity=1,
                narration=text(line.get("description") or notes, 500),
            )
            s.add(item)
            s.flush()
            t.line_items.add(item)
            expected[main, t.credited] += amount
            expected[acc, not t.credited] += amount
        t.post(s)
        s.commit()
        txn = t.id
    actual = Counter()
    for r in data(
        conn,
        "SELECT post_account_id id,entry_type side,amount FROM ledger WHERE transaction_id=?",
        txn,
    ):
        value = Decimal(str(r["amount"])) * 100
        actual[r["id"], r["side"] == "CREDIT"] += value
    require(actual == expected, "Engine posting differs from request")
    for acc, _ in actual:
        require(
            not data(
                conn,
                "SELECT 1 FROM statements WHERE account=? AND day>=?",
                acc,
                p["day"],
            ),
            "This bank statement period has already been reconciled",
        )
    record = conn.exec_driver_sql(
        "INSERT INTO activity(txn,kind,contact,due,detail) VALUES(?,?,?,?,?)",
        (
            txn,
            kind,
            person,
            due,
            json.dumps({**detail, "description": notes, "items": local_items(kind, p.get("items", []))}),
        ),
    ).lastrowid
    if kind in TARGET and p.get("allocations"):
        apply(conn, s, record, p["allocations"], p["day"])
    return record


def shift(d, frequency, anchor):
    months = PERIODS[frequency]
    if months <= 0:
        return d + timedelta(days={"Weekly": 7, "Daily": 1, "Biweekly": 14}[frequency])
    year, m = divmod(d.year * 12 + d.month - 1 + months, 12)
    return date(year, m + 1, min(anchor, calendar.monthrange(year, m + 1)[1]))


def schedule_total(p):
    """Face amount in cents for a saved template, without running a posting."""
    if p["kind"] == "Journal":
        return sum(money(line.get("debit") or "0", False) for line in p["lines"])
    if p["kind"] == "Invoice" and "invoice" in p:
        return invoicing.price(p)["total"]
    subtotal = sum(money(item["amount"]) for item in p["items"])
    return subtotal + w.rounded(subtotal * w.decimal(p.get("taxRate") or 0, 4) / 100)


def repeat(conn, p):
    freq = p["frequency"]
    require(
        p["kind"] in ("Sale", "Expense", "Invoice", "Bill", "Journal"),
        "This entry cannot recur",
    )
    start = date.fromisoformat(p["day"])
    template = {
        k: p[k]
        for k in (
            "day",
            "kind",
            "description",
            "due",
            "contact",
            "bank",
            "lines",
            "items",
            "taxRate",
            "job",
            "custom",
        )
        if k in p
    }
    if p["kind"] == "Invoice" and "invoice" in p:
        template["invoice"] = dict(p["invoice"], number="", files=[])
    conn.exec_driver_sql(
        "INSERT INTO schedules(frequency,anchor,next_day,payload) VALUES(?,?,?,?)",
        (
            freq,
            p["day"],
            shift(start, freq, start.day).isoformat(),
            json.dumps(template),
        ),
    )


def check_occurrence(schedule, when):
    last = schedule["last_posted"]
    if last:
        require(
            when > date.fromisoformat(last),
            f"This schedule already posted through {last}. Choose a later date.",
        )


def run(conn, s, i):
    r = one(conn, "SELECT * FROM schedules WHERE id=? AND active=1", i)
    d = date.fromisoformat(r["next_day"])
    check_occurrence(r, d)
    require(d <= date.today(), "This entry is not due yet")
    p = json.loads(r["payload"])
    if p["kind"] in ("Invoice", "Bill"):
        p["due"] = (
            d + (date.fromisoformat(p["due"]) - date.fromisoformat(p["day"]))
        ).isoformat()
    p["day"] = d.isoformat()
    result = post(conn, s, p)
    conn.exec_driver_sql(
        "UPDATE schedules SET last_posted=next_day, next_day=? WHERE id=?",
        (shift(d, r["frequency"], date.fromisoformat(r["anchor"]).day).isoformat(), i),
    )
    return result


def reconcile(conn, p):
    bank = local_id(p["bank"])
    require(chart(conn)[bank]["role"] == "BANK", "Select a bank account")
    end = day(p["day"])
    closing = money(p["closing"], False)
    last = data(
        conn, "SELECT * FROM statements WHERE account=? ORDER BY day DESC LIMIT 1", bank
    )
    opening = last[0]["closing"] if last else 0
    require(
        end <= date.today().isoformat() and (not last or end > last[0]["day"]),
        "Choose a later statement date through today",
    )
    eligible = {
        a["id"]: (a["txn"], sum(l["value"] for l in a["lines"] if l["account"] == bank))
        for a in register(conn)
        if a["day"] <= end and bank not in a["cleared"] and not a.get("voided")
    }
    ids = [local_id(value) for value in p["selected"]]
    require(
        len(ids) == len(set(ids))
        and all(i in eligible and eligible[i][1] for i in ids),
        "Select only uncleared bank entries",
    )
    require(
        opening + sum(eligible[i][1] for i in ids) == closing,
        "Statement difference must be zero",
    )
    i = conn.exec_driver_sql(
        "INSERT INTO statements(account,day,opening,closing) VALUES(?,?,?,?)",
        (bank, end, opening, closing),
    ).lastrowid
    for a in ids:
        conn.exec_driver_sql(
            "DELETE FROM account_flags WHERE bank=? AND activity=?", (bank, a)
        )
        conn.exec_driver_sql(
            "INSERT INTO cleared VALUES(?,?,?)", (i, bank, eligible[a][0])
        )
    return i


def dispatch(conn, s, p):
    op = p["op"]
    if op == "customField":
        return cf.define(conn, p["field"])
    if op == "invoiceSettings":
        return invoicing.save_settings(conn, p["settings"])
    if op == "importProducts":
        return catalog.prepare(conn, p, chart(conn), commit=True)
    if op == "stockCount":
        return stock.count(conn, p, source_forms.snapshot(conn), register(conn))
    if op == "product":
        return invoicing.product(conn, p["product"], chart(conn))
    if op == "invoiceCustomer":
        return contact(
            conn,
            dict(
                kind="Customer",
                name=p["name"],
                email=p.get("email", ""),
                address=p.get("address", ""),
            ),
        )
    if (
        op in ("post", "draft", "editDocument")
        and p.get("kind") == "Invoice"
        and "invoice" in p
    ):
        p = invoicing.normalize(conn, p)
    if op == "contact":
        return contact(conn, p)
    if op == "account":
        fields = cf.values(conn, dict(p, kind="Account"))
        key = account(conn, s, p)
        if fields or "custom" in p:
            cf.save_account(conn, key, fields)
        return key
    if op == "company":
        name = text(p["name"])
        if s is not None:
            s.entity.name = name
            s.commit()
        conn.exec_driver_sql("UPDATE company SET name=?", (name,))
        return name
    if op == "editDocument":
        prior_id = local_id(p.get("id"))
        require(not any(x["activity"] == prior_id for rows in fulfillment.batches(conn).values()
                        for x in rows), "Order portions cannot be replaced. Use a correction instead.")
        # Offset and replace inside mutate's outer transaction. The original
        # stays auditable even when its reference or customer changes.
        prior = one(conn, "SELECT kind FROM activity WHERE id=?", prior_id)
        require(
            prior["kind"] in ("Invoice", "Bill") and prior["kind"] == p["kind"],
            "Select the same invoice or bill to edit",
        )
        require(
            not p.get("frequency") and not p.get("draft"),
            "Edit one posted document at a time",
        )
        w.correct(conn, s, dict(id=prior_id, mode="Void", reason="Document edited"))
        return post(conn, s, p, replaces=prior_id)
    if op == "reconcile":
        return reconcile(conn, p)
    if op == "apply":
        return apply(conn, s, p.get("id"), p["allocations"], date.today().isoformat())
    if op == "run":
        return run(conn, s, p["id"])
    if op == "toggle":
        require(
            conn.exec_driver_sql(
                "UPDATE schedules SET active=1-active WHERE id=?", (p["id"],)
            ).rowcount
            == 1,
            "Unknown schedule",
        )
        return p["id"]
    if op not in ("draft", "post"):
        return w.dispatch(conn, s, p)
    if "fromSourceForm" in p:
        require(
            op == "draft" and set(p) <= {"op", "request", "version", "fromSourceForm", "quantities"},
            "Create a source draft before editing it",
        )
        form = p["fromSourceForm"]
        p = source_forms.start(conn, form, p.get("quantities"))
    else:
        form = source_forms.linked(conn, p)
    require(p["kind"] in PREFIX, "Unknown action")
    if p.get("draft"):
        require(
            conn.exec_driver_sql(
                "DELETE FROM drafts WHERE id=?", (p["draft"],)
            ).rowcount
            == 1,
            "Draft missing",
        )
    if op == "draft":
        cf.values(conn, p, draft=True)
        payload = {
            k: v for k, v in p.items() if k not in ("op", "version", "request", "draft")
        }
        result = conn.exec_driver_sql(
            "INSERT INTO drafts(payload) VALUES(?)", (json.dumps(payload),)
        ).lastrowid
        return source_forms.bind(conn, form, result, False)
    result = post(conn, s, p)
    source_forms.bind(conn, form, result, True)
    if p.get("frequency"):
        repeat(conn, p)
    return result


def mutate(path, p, *, party=None, deal=None):
    token = text(p["request"], 100)
    # Do not duplicate an entire statement, including skipped rows, in the retry log.
    if p.get("op") in ("import", "importProducts"):
        import hashlib

        payload = json.dumps(
            dict(p, body=hashlib.sha256(p["body"].encode()).hexdigest()), sort_keys=True
        )
    else:
        payload = json.dumps(p, sort_keys=True)
        if "invoice" in p or p.get("op") == "invoiceSettings":
            import hashlib

            payload = hashlib.sha256(payload.encode()).hexdigest()
    with transaction(path, True) as (conn, s):
        existing = data(conn, "SELECT * FROM actions WHERE request=?", token)
        if existing:
            require(
                existing[0]["payload"] == payload, "Request ID has already been used"
            )
            return json.loads(existing[0]["result"])
        require(
            one(conn, "SELECT version FROM company")["version"] == p["version"],
            "Books changed in another tab. Refresh before saving.",
        )
        resolved = resolve_party(conn, p, party)
        if p["op"] in ("draft", "post", "editDocument") and p.get("kind") == "Invoice":
            resolved = dict(resolved)
            resolved.pop("dealLinks", None)
            if p.get("opportunityId"):
                uid = str(uuid.UUID(p["opportunityId"]))
                require(
                    deal and deal["opportunityId"] == uid,
                    "Verify the opportunity in OwnBook",
                )
                customer = next(
                    (
                        c
                        for c in contact_list(conn)
                        if str(c["id"]) == str(resolved.get("contact"))
                    ),
                    {},
                )
                require(
                    customer.get("crm_id")
                    and (customer.get("crm_source"), customer["crm_id"])
                    in (("people", deal["personId"]), ("companies", deal["companyId"])),
                    "Select the opportunity’s company or point of contact",
                )
                require(
                    not p.get("frequency"), "A linked deal can only be invoiced once"
                )
                skip = local_id(p["id"]) if p["op"] == "editDocument" else None
                require(
                    not any(
                        a["id"] != skip
                        and not a.get("correction")
                        and a["kind"] == "Invoice"
                        and a.get("opportunityId") == uid
                        for a in register(conn)
                    ),
                    "This opportunity already has an invoice",
                )
                require(
                    not any(
                        d["id"] != p.get("draft")
                        and deal_id(json.loads(d["payload"])) == uid
                        for d in data(conn, "SELECT * FROM drafts")
                    ),
                    "Open the existing draft for this opportunity",
                )
                resolved.update(dealLinks=deal, opportunityId=uid)
        if p["op"] == "linkParty":
            require(resolved is not p, "Choose a person or company")
            result = resolved["contact"]
        else:
            result = dispatch(conn, s, resolved)
        conn.exec_driver_sql(
            "INSERT INTO actions VALUES(?,?,?)", (token, payload, json.dumps(result))
        )
        conn.exec_driver_sql("UPDATE company SET version=version+1")
        return result


def capital_paid(accounts, acts, end):
    """Spread a mixed bill's capital cost over actual payments, rounding cumulatively to cents."""
    capital = Counter()
    for bill in acts:
        if bill["kind"] != "Bill":
            continue
        equipment = sum(
            l["value"]
            for l in bill["lines"]
            if accounts[l["account"]]["role"] == "NON_CURRENT_ASSET"
        )
        if not equipment:
            continue
        paid = allocated = 0
        for link in bill.get("pastLinks", []):
            if link["day"] <= end:
                part = (link["amount"] * equipment + bill["total"] // 2) // bill[
                    "total"
                ]
                capital[link["id"]] += part
                capital[link["offset"]] -= part
        for link in bill["links"]:
            # Credit applications move no cash. A mixed payment covering
            # multiple bills cannot be split by asset class from source links.
            if link.get("reportOnly") or link.get("label") == "Credit applied":
                continue
            if "members" in link:
                payments = [m for m in link["members"] if m["kind"] == "Payment"]
                if not payments or any(m["kind"] == "Bill" for m in link["members"]):
                    continue
                link = {**payments[0], "day": link["day"]}
            if link["day"] > end:
                continue
            paid += link["amount"]
            next_total = (paid * equipment + bill["total"] // 2) // bill["total"]
            capital[link["id"]] += next_total - allocated
            allocated = next_total
    return capital


def correction_block(a):
    """Return the same reason for register actions and the write-time check."""
    if (a["imported"] or a.get("original") or a.get("correction")
            or a.get("voided") or a.get("replacedBy") or a["detail"].get("managed")):
        return "This entry is protected or already corrected"
    if a["cleared"]:
        return "Reopen the affected statement before correcting a reconciled entry"
    if a["links"] and a["kind"] not in TARGET:
        return "Reverse the linked payments first"
    return ""


def entry_status(a, today):
    if a.get("correction"):
        return "Voided" if a["correction"] == "Void" else "Reversed"
    if a.get("original"):
        return "Offset"
    if a["kind"] in ("Bill", "Invoice"):
        if not a["balance"]:
            return "Paid"
        if a["due"] and a["due"] < today:
            return "Overdue"
        return "Partial" if a["links"] else "Open"
    if a["day"] > today:
        return "Scheduled"
    if a["balance"]:
        return "Unapplied"
    return "Cleared" if a["cleared"] else "Posted"


def document_number(row):
    """Customer-facing number. Preserve the posting number and original reference separately."""
    detail = row["detail"]
    reference = row.get("ref") or ""
    return str(detail.get("invoice", {}).get("number") or detail.get("sourceRef")
               or (reference if not reference.startswith("Twenty-") else "")
               or row.get("num") or f"Entry {row['id']}")


def bank_state(row, account, today):
    """A transfer can be reconciled independently on each bank statement."""
    if row.get("voided"):
        return "Voided"
    if row["day"] > today:
        return "Scheduled"
    if account in row["cleared"]:
        return "Reconciled"
    return "Cleared" if account in row.get("marked", []) else "Open"


def bank_delta(row, bank_ids, through):
    """Cash across accounts, excluding both sides of a void but retaining dated reversals."""
    if row.get("voided") or row["day"] > through:
        return 0
    return sum(line["value"] for line in row["lines"] if line["account"] in bank_ids)


def reports(accounts, acts, start, end, projection=None):
    start, end = day(start), day(end)
    require(start <= end, "Invalid date range")
    bank_ids = {i for i, account in accounts.items() if account["role"] == "BANK"}
    capital = capital_paid(accounts, acts, end)
    # Apply the source trial's fiscal presentation only. Never rewrite postings or period activity.
    carried = Counter()
    if projection:
        retained, month = projection
        stop = date.fromisoformat(end)
        boundary = date(stop.year - int(stop.month < month), month, 1).isoformat()
        require(accounts[retained]["role"] == "EQUITY", "Invalid retained earnings account")
    balances = Counter()
    period = Counter()
    # The report always displays all five rows, even for a period with no activity.
    cash = dict(opening=0, operating=0, investing=0, financing=0, closing=0)
    months = defaultdict(lambda: {"inflow": 0, "outflow": 0})
    for a in acts:
        if a["day"] > end:
            continue
        for l in a["lines"]:
            i, v = l["account"], l["value"]
            balances[i] += v
            if projection and a["day"] < boundary and book.ROOTS[accounts[i]["role"]] in ("Income", "Expenses"):
                carried[i] -= v
                carried[retained] += v
            if a["day"] >= start:
                period[i] += v
        net = bank_delta(a, bank_ids, end) if a["day"] >= start else 0
        if net:
            if (
                a["detail"].get("managed") == "trade"
                and a["detail"].get("assetKind") == "Security"
            ):
                cash["investing"] += net
                months[a["day"][:7]]["inflow" if net > 0 else "outflow"] += abs(net)
                continue
            # Classify only entries moving cash. A bill alone never creates cash flows.
            for l in a["lines"]:
                role = accounts[l["account"]]["role"]
                if role == "BANK":
                    continue
                section = (
                    "investing"
                    if role in ("NON_CURRENT_ASSET", "CONTRA_ASSET")
                    else "financing"
                    if role in ("EQUITY", "NON_CURRENT_LIABILITY")
                    else "operating"
                )
                cash[section] -= l["value"]
            if capital[a["id"]]:
                cash["investing"] -= capital[a["id"]]
                cash["operating"] += capital[a["id"]]
            months[a["day"][:7]]["inflow" if net > 0 else "outflow"] += abs(net)
    bs = Counter()
    pl = Counter()
    trial = []
    for i, a in accounts.items():
        role = a["role"]
        root = book.ROOTS[role]
        v = balances[i] + carried[i]
        trial.append(dict(**a, net=v, change=period[i], group=root, journalNet=balances[i]))
        if root in ("Expenses", "Income"):
            pl[root] += period[i] if root == "Expenses" else -period[i]
            bs["Earnings"] -= v
        else:
            bs[root] += v if root == "Assets" else -v
        if role == "BANK":
            cash["closing"] += v
            cash["opening"] += v - period[i]
    require(
        bs["Assets"] == bs["Equity"] + bs["Liabilities"] + bs["Earnings"],
        "Balance sheet mismatch",
    )
    require(
        cash["closing"]
        == sum(cash[k] for k in ("opening", "operating", "investing", "financing")),
        "Cash flow mismatch",
    )
    return {
        "trial": trial,
        "bs": bs,
        "pl": pl,
        "cash": cash,
        "months": months,
        "start": start,
        "end": end,
    }


def check(path, *, initial=None):
    """Independent arithmetic check of saved entries, open items and bank statements."""
    with transaction(path, False) as (conn, _s):
        require(
            one(conn, "PRAGMA quick_check")["quick_check"] == "ok"
            and not data(conn, "PRAGMA foreign_key_check"),
            "Storage integrity check failed",
        )
        accounts = chart(conn)
        acts = register(conn)
        require(
            len(acts) == one(conn, 'SELECT count(*) n FROM "transaction"')["n"],
            "Incomplete transaction register",
        )
        require(acts, "Post at least one transaction first")
        from preservation.reconciliation import verify_attachments
        verify_attachments(conn, acts)
        roles = {a["name"]: a["role"] for a in accounts.values()}
        posted = {}
        totals = Counter()
        for a in acts:
            if a["kind"] == "Invoice" and "invoice" in a["detail"]:
                inv = a["detail"]["invoice"]
                prices = invoicing.price(dict(a["detail"], invoice=inv))
                require(
                    prices == inv["pricing"]
                    and prices["total"] == a["detail"].get("foreignTotal", a["total"]),
                    "Invoice pricing differs from the ledger",
                )
            rows = []
            for l in a["lines"]:
                name = accounts[l["account"]]["name"]
                rows.append((name, l["value"]))
                totals[name] += l["value"]
            posted[a["num"], a["day"]] = rows
        for doc, pay, role, sign in [
            ("Invoice", "Receipt", "RECEIVABLE", 1),
            ("Bill", "Payment", "PAYABLE", -1),
        ]:
            due = sum(
                (a["balance"] if a["kind"] == doc else -a["balance"])
                for a in acts
                if a["kind"] in (doc, pay)
                or credit_groups.CREDIT_TARGET.get(a["kind"]) == doc
            )
            require(
                due
                == sign * sum(totals[name] for name in roles if roles[name] == role),
                f"{role} differs from open documents and unapplied payments",
            )
        w.validate_balances(conn, acts, accounts, totals)
        previous = Counter()
        ledger = {a["txn"]: a for a in acts}
        for r in data(conn, "SELECT * FROM statements ORDER BY day"):
            bank = r["account"]
            cleared = data(conn, "SELECT * FROM cleared WHERE statement=?", r["id"])
            require(
                all(
                    t["account"] == bank and ledger[t["txn"]]["day"] <= r["day"]
                    for t in cleared
                ),
                "Invalid statement items",
            )
            movement = sum(
                l["value"]
                for t in cleared
                for l in ledger[t["txn"]]["lines"]
                if l["account"] == bank
            )
            require(
                previous[bank] == r["opening"]
                and r["opening"] + movement == r["closing"],
                "Statement difference",
            )
            previous[bank] = r["closing"]
        controls = {
            "from": acts[-1]["day"],
            "through": acts[0]["day"],
            "transactions": len(acts),
            "movement": {
                k: format(Decimal(totals[k]).scaleb(-2), ".2f") for k in roles
            },
        }
        book.audit(controls, roles, posted)
        result = {"entries": len(acts), "accounts": len(roles)}
        if _s is None:
            if proof := te.audit(conn):
                result["tryton"] = proof
            result["engine"] = te.LABEL
        if initial and initial[0].get("qbo", {}).get("trialVerified"):
            from preservation import balances

            directory = dict(conn.exec_driver_sql(
                "SELECT source_id,local_id FROM source_directory WHERE kind='Account'"
            ).all())
            source_snapshots.verify_stock(conn, initial[2], directory)
            source_snapshots.verify_workforce(source_snapshots.workforce_snapshot(conn), initial[2])
            result["balanceProof"] = balances.verify(*initial, accounts, acts, directory)
        return result


def imported_activity_kind(act, accounts):
    """Route cash documents for display without changing their posted identity."""
    detail = act["detail"]
    if not act["imported"] or act["kind"] != "Imported" or any(
        key in detail for key in ("prepayment", "revisionOf", "inventoryMovement")
    ):
        return act["kind"]
    entity = detail.get("sourceEntity")
    if entity == "JournalEntry":
        entity = {"spendmoney": "Purchase", "receivemoney": "SalesReceipt"}.get(detail.get("cashSource"))
    if entity not in ("SalesReceipt", "Purchase"):
        return act["kind"]
    totals = Counter()
    for line in act["lines"]:
        role = accounts[line["account"]]["role"]
        totals[role] += line["value"]
        totals[book.ROOTS[role]] += line["value"]
    # Do not turn refunds, transfers, capital contributions or loan proceeds
    # into cash sales or operating expenses merely because money moved.
    sale = entity == "SalesReceipt"
    if detail.get("cashSource"):
        if sale and (totals["BANK"] <= 0 or totals["Income"] >= 0):
            return act["kind"]
        if not sale and (totals["BANK"] >= 0 or totals["Expenses"] <= 0):
            return act["kind"]
    elif sale:
        if totals["BANK"] < 0 or totals["Income"] > 0:
            return act["kind"]
    elif totals["Expenses"] <= 0 or (totals["BANK"] >= 0 and totals["CURRENT_LIABILITY"] >= 0):
        return act["kind"]
    return cf.QBO_KINDS[entity]


def snapshot(path, start=None, end=None):
    today = date.today().isoformat()
    with transaction(path, False) as (conn, _s):
        accounts = chart(conn)
        acts = register(conn)
        bank_ids = {i for i, account in accounts.items() if account["role"] == "BANK"}
        for act in acts:
            act["kind"] = imported_activity_kind(act, accounts)
            # Keep the face amount for allocation and verification. Imported
            # refunds and stock changes carry direction outside the generic kind.
            if act["imported"]:
                movement = act["detail"].get("inventoryMovement")
                if movement:
                    act["displayTotal"] = cents(movement["change"])
                elif act["detail"].get("sourceEntity") == "RefundReceipt":
                    act["displayTotal"] = -abs(act["total"])
            act.update(documentNumber=document_number(act), paymentState=entry_status(act, today),
                       correctionBlock=correction_block(act),
                       cashDelta=bank_delta(act, bank_ids, today),
                       bankStates={str(i): bank_state(act, i, today)
                                   for i in {line["account"] for line in act["lines"]} & bank_ids})
            if act["imported"] and (values := line_values(act["detail"].get("sourceLines"))):
                act["detail"]["sourceLineFields"] = values
            if act["imported"] and (journal := line_values(act["detail"].get("journalFieldLines"))):
                act["detail"]["journalFields"] = journal
        schedules = data(conn, "SELECT * FROM schedules ORDER BY next_day")
        drafts = data(conn, "SELECT * FROM drafts ORDER BY id DESC")
        for r in drafts + schedules:
            r["payload"] = json.loads(r["payload"])
        for schedule in schedules:
            schedule["total"] = schedule_total(schedule["payload"])
        forms = source_forms.snapshot(conn)
        connections.connect(acts, forms)
        opening = source_snapshots.stock_snapshot(conn)
        cf.attach_accounts(conn, accounts)
        projection = None
        if data(conn, "SELECT 1 FROM sqlite_master WHERE name='fiscal_projection'"):
            projection = conn.exec_driver_sql("SELECT retained,month FROM fiscal_projection").one()
        trend = reports(
            accounts,
            acts,
            (date.today().replace(day=1) - timedelta(days=365)).isoformat(),
            today,
        )["months"]
        return {
            **({"engine": te.LABEL} if _s is None else {}),
            **w.extras(conn),
            **invoicing.snapshot(conn),
            "customFields": cf.definitions(conn),
            "trend": trend,
            "today": today,
            "company": one(conn, "SELECT * FROM company"),
            "contacts": cf.attach_contacts(conn, contact_list(conn)),
            "sourceForms": forms,
            "openingStock": opening,
            "stockPosition": stock.position(opening, forms, acts, today),
            "stockCounts": stock.counts(conn),
            **source_snapshots.workforce_snapshot(conn),
            "sourceDirectory": data(conn, "SELECT * FROM source_directory")
            if data(conn, "SELECT 1 FROM sqlite_master WHERE name='source_directory'")
            else [],
            "accounts": list(accounts.values()),
            "roles": book.ROOTS,
            "purchasable": [a.name for a in PA.Account.purchasables],
            "acts": acts,
            "statements": data(conn, "SELECT * FROM statements ORDER BY day DESC"),
            "schedules": schedules,
            "drafts": drafts,
            "reports": reports(
                accounts, acts, start or today[:4] + "-01-01", end or today, projection
            ),
        }


def seed(c, s):
    today = date.today()

    def ago(n):
        return max(today.replace(month=1, day=1), today - timedelta(days=n)).isoformat()

    ids = {a["name"]: i for i, a in chart(c).items()}
    bank = ids["Checking"]
    customers = [
        contact(c, {"kind": "Customer", "name": n})
        for n in ("Cedar & Finch", "Juniper Studio", "Orbit Architects", "Elm House")
    ]
    vendors = [
        contact(c, {"kind": "Vendor", "name": n})
        for n in ("Fieldwork Supply", "West End Offices", "Paperplane Software")
    ]
    post(
        c,
        s,
        {
            "kind": "Journal",
            "day": ago(190),
            "description": "Opening capital",
            "lines": [
                {"account": bank, "debit": "15000"},
                {"account": ids["Owner equity"], "credit": "15000"},
            ],
        },
    )

    def enter(kind, days, party, amount, category, notes, terms=30):
        d = ago(days)
        p = {
            "kind": kind,
            "contact": party,
            "bank": bank,
            "day": d,
            "due": (date.fromisoformat(d) + timedelta(days=terms)).isoformat(),
            "description": notes,
            "items": [
                {"account": ids[category], "amount": str(amount), "description": notes}
            ],
        }
        return post(c, s, p), p

    for j, (inc, cost) in enumerate(
        [
            (7400, 3620),
            (9850, 4530),
            (8650, 3260),
            (12800, 5395),
            (11300, 3850),
            (14750, 5810),
        ]
    ):
        n = (5 - j) * 30 + 8
        enter("Sale", n, customers[j % 4], inc, "Service revenue", "Design services")
        enter("Expense", n - 1, vendors[1], cost, "Rent", "Studio rent")
    inv, _ = enter(
        "Invoice", 38, customers[0], 6450, "Service revenue", "Brand identity"
    )
    post(
        c,
        s,
        {
            "kind": "Receipt",
            "day": ago(6),
            "bank": bank,
            "contact": customers[0],
            "description": "First installment",
            "amount": "2500",
            "allocations": [{"id": inv, "amount": "2500"}],
        },
    )
    enter("Bill", 13, vendors[0], 1340, "Supplies", "Print materials", 15)
    _, p = enter("Expense", 32, vendors[2], 89, "Software", "Workspace subscription")
    repeat(c, dict(**p, frequency="Monthly"))
    enter("Invoice", 4, customers[1], 3200, "Service revenue", "Website design", 14)
    enter("Bill", 3, vendors[1], 2400, "Rent", "Workshop space", 14)
    enter("Expense", 2, vendors[0], "315.50", "Supplies", "Office supplies")
    enter("Sale", 1, customers[2], 1750, "Service revenue", "Site consultation")
    enter("Invoice", 0, customers[3], 4800, "Service revenue", "Interior design", 21)
