"""Per-book metadata. No custom value participates in journal arithmetic."""

import json
import re
import uuid
from datetime import date

from migration import require
from preservation.fields import namespace as field_namespace

KINDS = {
    "Invoice",
    "Bill",
    "Expense",
    "Sale",
    "Payment",
    "Receipt",
    "Journal",
    "Account",
}
TYPES = {"Text", "Number", "Date", "Dropdown", "Yes / No"}
QBO_KINDS = {
    "SalesReceipt": "Sale",
    "Purchase": "Expense",
    "JournalEntry": "Journal",
    "Payment": "Receipt",
    "BillPayment": "Payment",
}


def install(c):
    c.exec_driver_sql(
        "CREATE TABLE IF NOT EXISTS book_fields (id TEXT PRIMARY KEY, spec TEXT NOT NULL)"
    )
    c.exec_driver_sql(
        "CREATE TABLE IF NOT EXISTS account_fields (account INTEGER PRIMARY KEY REFERENCES account(id), payload TEXT NOT NULL)"
    )


def present(c):
    return c.exec_driver_sql(
        "SELECT 1 FROM sqlite_master WHERE type='table' AND name='book_fields'"
    ).scalar()


def definitions(c):
    if not present(c):
        return []
    return [
        json.loads(r[0])
        for r in c.exec_driver_sql("SELECT spec FROM book_fields ORDER BY rowid")
    ]


def store(c, spec):
    c.exec_driver_sql(
        "INSERT INTO book_fields VALUES(?,?) ON CONFLICT(id) DO UPDATE SET spec=excluded.spec",
        (spec["id"], json.dumps(spec)),
    )
    return spec["id"]


def define(c, p):
    specs = definitions(c)
    prior = next((f for f in specs if f["id"] == p.get("id")), None)
    require(not p.get("id") or prior, "Unknown custom field")
    name = p["label"]
    require(
        isinstance(name, str) and 0 < len(name.strip()) <= 80 and name.isprintable(),
        "Enter a field name up to 80 characters",
    )
    name = name.strip()
    require(
        all(f == prior or f["label"].casefold() != name.casefold() for f in specs),
        "A field with this name already exists",
    )
    typ = p["type"]
    require(
        typ in TYPES and (not prior or prior["type"] == typ),
        "Field type cannot be changed",
    )
    kinds = p["kinds"]
    allowed = KINDS | (set(prior["kinds"]) if prior else set())
    require(
        isinstance(kinds, list) and kinds and set(kinds) <= allowed,
        "Choose where this field appears",
    )
    options = []
    if typ == "Dropdown":
        opts = p["options"]
        require(
            isinstance(opts, list) and 1 <= len(opts) <= 100, "Enter 1 to 100 choices"
        )
        for val in opts:
            require(
                isinstance(val, str)
                and 0 < len(val.strip()) <= 100
                and val.isprintable(),
                "Invalid dropdown choice",
            )
            options.append(val.strip())
        require(
            len({s.casefold() for s in options}) == len(options),
            "Choices must be unique",
        )
        require(
            not prior or set(prior["options"]) <= set(options),
            "Keep existing choices for older records",
        )
    for flag in ("print", "required", "active", "column"):
        require(isinstance(p.get(flag, False), bool), "Invalid field setting")
    spec = dict(
        prior or {},
        id=prior["id"] if prior else uuid.uuid4().hex,
        label=name,
        type=typ,
        options=options,
        kinds=sorted(set(kinds)),
        active=p.get("active", True),
        required=p.get("required", False),
        print=p.get("print", False),
        column=p.get("column", False),
    )
    if not prior and p.get("sourceId"):
        spec["sourceId"] = str(uuid.UUID(p["sourceId"]))
        require(
            p.get("sourceObject") in ("companies", "people", "opportunities"),
            "Unknown OwnBook object",
        )
        spec["sourceObject"] = p["sourceObject"]
        require(
            not any(f.get("sourceId") == spec["sourceId"] for f in specs),
            "This OwnBook field is already linked",
        )
    if set(kinds) == {"Account"}:
        spec["print"] = False
        spec["column"] = False
    return store(c, spec)


def values(c, p, *, draft=False, internal=False):
    raw = p.get("custom", {})
    require(isinstance(raw, dict), "Invalid custom fields")
    result = {}
    specs = {f["id"]: f for f in definitions(c)}
    require(set(raw) <= specs.keys(), "Unknown custom field in this book")
    for key, f in specs.items():
        value = raw.get(key, "")
        require(isinstance(value, str), "Invalid value for " + f["label"])
        value = value.strip()
        enabled = f["active"] and p["kind"] in f["kinds"]
        if not enabled:
            require(
                not value,
                "Clear inactive field "
                + f["label"]
                + " or restore it in Custom fields",
            )
            continue
        if not value:
            require(draft or internal or not f["required"], f["label"] + " is required")
            continue
        typ = f["type"]
        valid = len(value) <= 1000 and all(
            ch.isprintable() or ch in "\n\r\t" for ch in value
        )
        if typ == "Number":
            valid = bool(
                re.fullmatch(
                    r"[+-]?(?:[0-9]{1,30}(?:\.[0-9]{1,12})?|\.[0-9]{1,12})", value
                )
            )
        elif typ == "Date":
            try:
                valid = date.fromisoformat(value).isoformat() == value
            except ValueError:
                valid = False
        elif typ == "Dropdown":
            valid = value in f["options"]
        elif typ == "Yes / No":
            valid = value in ("Yes", "No")
        require(valid, "Check the value for " + f["label"])
        result[key] = dict(label=f["label"], value=value, print=f["print"])
    return result


def attach_accounts(c, accounts):
    if present(c):
        for key, raw in c.exec_driver_sql("SELECT account,payload FROM account_fields"):
            accounts[key]["custom"] = json.loads(raw)


def save_account(c, key, fields):
    c.exec_driver_sql(
        "INSERT INTO account_fields VALUES(?,?) ON CONFLICT(account) DO UPDATE SET payload=excluded.payload",
        (key, json.dumps(fields)),
    )


def attach_contacts(c, contacts):
    # Pre-existing books do not have this optional table.
    if c.exec_driver_sql(
        "SELECT 1 FROM sqlite_master WHERE type='table' AND name='source_contact_fields'"
    ).first():
        by_id = {row["id"]: row for row in contacts}
        for key, raw in c.exec_driver_sql("SELECT contact,payload FROM source_contact_fields"):
            by_id[key]["custom"] = json.loads(raw)
    return contacts


class ImportFields:
    """Identify fields by source namespace and definition, never by a document number."""

    def __init__(self, c, labels=None):
        self.c = c
        self.labels = labels or {}
        self.specs = {}
        self.names = set()

    def read(self, entity, record):
        result = {}
        scope = QBO_KINDS.get(entity, entity)
        namespace = field_namespace(entity)
        rows = record.get("CustomField") or []
        require(isinstance(rows, list), "Invalid QuickBooks CustomField list")
        for row in rows:
            require(isinstance(row, dict), "Invalid QuickBooks custom field")
            definition = (
                str(row["DefinitionId"]).strip()
                if row.get("DefinitionId") is not None
                else ""
            )
            label = str(row.get("Name") or "").strip()
            require(definition or label, "QuickBooks custom field has no identifier")
            origin = row.get("OwnBookOrigin")
            identity = (namespace, "id" if definition else "name", definition or label.casefold())
            if origin:
                # Recreate the same per-company key on restore. A CSV label is never a provider ID.
                if origin.get("columnId"):
                    identity = (origin["columnId"], *identity)
                identity = (origin["provider"], origin["company"], *identity)
            spec = self.specs.get(identity)
            if spec is None:
                title = (self.labels.get((namespace, definition)) or label or "QuickBooks field " + definition)[:80]
                name = title
                n = 1
                while name.casefold() in self.names:
                    n += 1
                    suffix = f" ({namespace} {n})"
                    name = title[: 80 - len(suffix)] + suffix
                self.names.add(name.casefold())
                spec = dict(
                    id=(uuid.uuid5(uuid.NAMESPACE_URL, json.dumps(identity)).hex
                        if origin else uuid.uuid4().hex),
                    label=name,
                    type="Text",
                    active=True,
                    required=False,
                    print=False,
                    kinds=[],
                    options=[],
                    **(dict(fileSource=dict(provider=origin["provider"], namespace=namespace, label=label, definition=definition))
                       if origin else dict(qbo=dict(namespace=namespace, definition=definition))),
                )
                if origin and origin.get("columnId"):
                    spec["fileSource"]["columnId"] = origin["columnId"]
                self.specs[identity] = spec
            if scope not in spec["kinds"]:
                spec["kinds"].append(scope)
                store(self.c, spec)
            supplied = [
                (k, v)
                for k, v in row.items()
                if k.endswith("Value") and v is not None and v != ""
            ]
            if not supplied:
                continue
            require(
                len(supplied) == 1 and spec["id"] not in result,
                "Ambiguous QuickBooks custom field value",
            )
            key, val = supplied[0]
            value = (
                val
                if isinstance(val, str)
                else json.dumps(val, ensure_ascii=False, allow_nan=False)
            )
            result[spec["id"]] = dict(
                label=label or spec["label"],
                value=value,
                print=False,
                sourceType=row.get("Type") or key,
                definition=definition,
                **({"trackingOptionId":row["TrackingOptionID"]} if row.get("TrackingOptionID") else {}),
            )
        return result
