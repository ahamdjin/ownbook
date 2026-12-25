"""Native record-table data for the accounting views, scoped to one book."""
import json
from datetime import date
from decimal import InvalidOperation
from decimal import Decimal
from pathlib import Path

if __package__:
    from .workspace_config import CONFIG
else:
    from workspace_config import CONFIG

NEGATIVE_DOCUMENT_KINDS = frozenset(CONFIG["negativeDocumentKinds"])
LISTS = json.loads((Path(__file__).parent / "src/records/lists.json").read_text())
OBJECTS = ["ledger" + spec[0] for spec in LISTS.values()]
FIELDS = {}
for key, title, icon, columns in LISTS.values():
    fields = ["id", "name"]
    for column in columns[1:]:
        field = column.split(":")[0]
        if column.endswith(":CURRENCY"):
            field += " {amountMicros currencyCode}"
        fields.append(field)
    FIELDS["ledger" + key + "s"] = " ".join(fields)


def signed_amount(kind, amount):
    """Direction for native currency fields only. Keep original document values intact."""
    if kind in NEGATIVE_DOCUMENT_KINDS:
        return -abs(amount)
    return amount


def source_money(value, currency, kind=None):
    if value is None or value == "" or not currency:
        return None
    try:
        micros = Decimal(str(value)) * 1000000
        if not micros.is_finite() or micros != micros.to_integral_value() or abs(micros) > 2**63-1:
            return None
        return dict(amountMicros=str(signed_amount(kind, int(micros))), currencyCode=currency)
    except InvalidOperation:
        return None


def source_date(value):
    try:
        return date.fromisoformat(value).isoformat()
    except (ValueError, TypeError):
        return None


REPORTS = [
    ("Profit & loss", "Financial statements", "Date range"),
    ("Balance sheet", "Financial statements", "As of"),
    ("Cash flow", "Financial statements", "Date range"),
    ("Trial balance", "Accounting", "As of"),
    ("General ledger", "Accounting", "Date range"),
    ("Custom detail", "Accounting", "Date range"),
]


def project_lists(b, identity, money):
    # Schema installation also imports this module without the book engine.
    from operations import bank_state, document_number

    rows = {kind: [] for kind in FIELDS}

    def add(key, pk, name, **fields):
        rows["ledger" + key + "s"].append(
            dict(id=identity(key, pk), name=str(name or pk), **fields)
        )

    banks = {a["id"]: a["name"] for a in b.get("accounts", []) if a["role"] == "BANK"}
    accounts = {a["id"]: a["name"] for a in b.get("accounts", [])}
    totals = dict.fromkeys(banks, 0)
    for a in reversed(b["acts"]):
        moves = {}
        for line in a.get("lines", []):
            account = line["account"]
            if account in banks:
                moves[account] = moves.get(account, 0) + line["value"]
        for account, value in moves.items():
            if not value:
                continue
            state = bank_state(a, account, b.get("today", "9999-12-31"))
            posted = state not in ("Voided", "Scheduled")
            if posted:
                totals[account] += value
            pk = f'{a["id"]}/{account}'
            name = document_number(a)
            fields = dict(
                entryDay=a["day"], bankName=banks[account],
                partyName=a["party"] or "",
                bankDescription=a.get("bankDescriptions", {}).get(str(account))
                or a["detail"].get("description") or a.get("ref") or "",
                category=", ".join(dict.fromkeys(accounts[line["account"]] for line in a["lines"]
                    if line["account"] != account and line["account"] in accounts and line["value"])),
                spent=money(value) if posted and value < 0 else None,
                received=money(value) if posted and value > 0 else None,
                amount=money(value),
                recordState=state,
            )
            add("BankLine", pk, name, balance=money(totals[account]), **fields)
            add("ReconciliationLine", pk, name, **fields)

    for s in b.get("schedules", []):
        payload = s["payload"]
        add("Schedule", s["id"], payload.get("description") or payload["kind"],
            entryKind=payload["kind"], frequency=s["frequency"], nextDay=s["next_day"],
            amount=money(signed_amount(payload["kind"], s["total"])) if s.get("total") is not None else None,
            recordState="Active" if s["active"] else "Paused")
    for title, group, basis in REPORTS:
        add("Report", title, title, reportGroup=group, dateBasis=basis)
    accounts = {a["id"]: a["name"] for a in b.get("accounts", [])}
    for item in b.get("budgets", []):
        add("Plan", f'budget/{item["account"]}/{item["month"]}', accounts.get(item["account"]),
            planKind="Budget", periodLabel=item["month"], amount=money(item["amount"]), recordState="")
    for item in b.get("jobs", []):
        add("Plan", "job/" + str(item["id"]), item["name"], planKind="Job",
            periodLabel="", amount=None, recordState="")
    for item in b.get("loans", []):
        remaining = item["terms"][item["paid"]:]
        add("Plan", "loan/" + str(item["id"]), item["name"], planKind="Loan",
            periodLabel=remaining[0]["day"] if remaining else "",
            amount=money(remaining[0]["total"]) if remaining else None,
            recordState="Active" if remaining else "Paid")
    for h in b.get("holdings", []):
        add("Holding", h["id"], h["symbol"], holdingKind=h["kind"], quantity=h["qty"]/1e6,
            quotedDay=h["quoted"] or None, amount=money(h["value"]), basis=money(h["cost"]), gain=money(h["gain"]))
    for item in b.get("sourceForms", []):
        add("SourceForm", item["id"], item.get("title") or item["kind"], entryKind=item["kind"],
            entryDay=source_date(item.get("day")), partyName=item.get("party") or "",
            amount=source_money(item.get("amount"), item.get("currency"), item["kind"]),
            recordState=item.get("status") or "",
            reference=str(item["sourceId"]))
    for item in b.get("openingStock", []):
        add("StockItem", item["id"], item["name"], sku=item["sku"] or "", entryDay=source_date(item.get("day")),
            quantity=float(item["quantity"]), amount=source_money(item["value"], item.get("currency") or "USD"))
    # Use the source row position, including rows with missing or repeated provider IDs.
    for kind, collection in (("Employee", "sourceEmployees"), ("Time", "sourceTime")):
        for item in b.get(collection, []):
            state = ("Active" if item.get("active") else "Inactive") if kind == "Employee" else item.get("billableStatus")
            add("WorkRecord", kind + "/" + str(item["id"]), item.get("name") or kind,
                entryKind=kind, entryDay=source_date(item.get("day")), duration=item.get("seconds"),
                partyName=item.get("customer") or "", recordState="Needs review" if item.get("reason") else state or "",
                reference=str(item["sourceId"]))
    for item in b.get("sourceDirectory", []):
        key = f'{item["kind"]}/{item["source_id"]}'
        add("ImportRecord", key, key, entryKind=item["kind"], reference=str(item["source_id"]),
            recordState="Active" if item["active"] else "Inactive")
    return rows
