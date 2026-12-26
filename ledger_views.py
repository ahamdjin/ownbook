"""Rebuild the local Twenty read models from committed accounting data only."""

import http.client
import crm
import workspace
import json
import threading
import uuid
from pathlib import Path
import re

from operations import bank_delta, document_number, entry_status, snapshot
from twenty.records import FIELDS, project_lists, signed_amount

KEY = Path(__file__).resolve().parent / "data/twenty-ledger.key"
LOCK = threading.Lock()

# Top-level queries support 200 rows. Import and immediate tab opens
# share the workspace key's 100 requests/minute, including directory reads.
READ_PAGE_SIZE = 200
CREATE_BATCH_SIZE = 100


class NativeTransportError(ConnectionError):
    """A local view request was interrupted, possibly after the server wrote it."""


def request(method, path, data=None):
    port, key_file = workspace.target(KEY)
    token = key_file.read_text().strip()
    conn = http.client.HTTPConnection("127.0.0.1", port, timeout=10)
    try:
        conn.request(
            method,
            "/" + path,
            json.dumps(data) if data is not None else None,
            {
                "Authorization": "Bearer " + token,
                "Content-Type": "application/json",
            },
        )
        res = conn.getresponse()
        result = json.load(res)
        if res.status >= 300 or result.get("errors"):
            raise ValueError(
                "Local read model unavailable: "
                + str(result.get("messages", result.get("errors", [])))[:210]
            )
        return result["data"]
    except (OSError, http.client.IncompleteRead) as error:
        raise NativeTransportError("Local view connection interrupted") from error
    finally:
        conn.close()


def money(cents):
    if type(cents) is not int:
        raise ValueError("Integer cents required")
    return {"amountMicros": str(cents * 10000), "currencyCode": "USD"}


def record_id(book_key, kind, key):
    return str(uuid.uuid5(uuid.NAMESPACE_URL, f"https://ledgerarchive.test/{book_key}/{kind}/{key}"))


def transaction_columns(row, bank_ids, today):
    """Project settled bank movement once, independent of document face value."""
    amount = bank_delta(row, bank_ids, today)
    title = next(
        (text.strip() for text in (row.get("party"), row["detail"].get("description"))
         if isinstance(text, str) and text.strip()),
        {"Sale": "Sales receipt", "Receipt": "Payment received",
         "Payment": "Bill payment", "Journal": "Journal entry"}.get(row["kind"], row["kind"]),
    )
    return {
        "transactionTitle": title,
        "moneyIn": money(amount) if amount > 0 else None,
        "moneyOut": money(amount) if amount < 0 else None,
    }


def project(book_key, b):
    def identity(kind, key):
        return record_id(book_key, kind, key)

    name = b["company"]["name"]
    parties = {c["id"]: c for c in b["contacts"]}
    bank_ids = {a["id"] for a in b["accounts"] if a["role"] == "BANK"}
    entries = []
    for a in b["acts"]:
        c = parties.get(a["contact"], {})

        def link(kind):
            return c.get("crm_id") if c.get("crm_source") == kind else None

        entries.append(
            dict(
                id=identity("entry", a["id"]),
                name=document_number(a),
                **transaction_columns(a, bank_ids, b["today"]),
                entryKind=a["kind"],
                entryDay=a["day"],
                dueDay=a["due"] or None,
                amount=money(signed_amount(a["kind"], a.get("displayTotal", a["total"]))),
                balance=money(signed_amount(a["kind"], a["balance"]))
                if a["kind"] in ("Invoice", "Bill") or a["balance"]
                else None,
                paymentState=entry_status(a, b["today"]),
                memo=a["detail"].get("description") or "",
                reference=a["detail"].get("invoice", {}).get("reference")
                or a.get("ref")
                or "",
                bookName=name,
                companyId=link("companies") or a.get("dealLinks", {}).get("companyId"),
                personId=link("people") or a.get("dealLinks", {}).get("personId"),
                opportunityId=a.get("opportunityId"),
            )
        )
    accounts = [
        dict(
            id=identity("account", a["id"]),
            name=a["name"],
            accountGroup=a["group"],
            accountType=a["role"].replace("_", " ").capitalize(),
            balance=money(a["net"]),
            bookName=name,
        )
        for a in b["reports"]["trial"]
    ]
    return {"transactions": entries, "ledgerAccounts": accounts, **project_lists(b, identity, money)}


def transaction_collection():
    # A previously installed offline book retains its own schema until upgraded.
    business = workspace.active.get()
    routes = (business.root if business else KEY.parent) / "record-lists.json"
    if routes.is_file() and json.loads(routes.read_text()).get("invoices", [""])[0] == "/objects/ledgerEntries":
        return "ledgerEntries"
    return "transactions"


CURRENCY_FIELDS = ("amount", "balance", "basis", "gain", "moneyIn", "moneyOut", "spent", "received")


def update_fields(previous, current):
    """Clear both parts of a native money field. A bare null leaves its old amount intact."""
    changes = {key: value for key, value in current.items() if previous.get(key) != value}
    for key in CURRENCY_FIELDS:
        if key in changes and changes[key] is None:
            changes[key] = {"amountMicros": None, "currencyCode": None}
    return changes


def existing(kind, *, legacy_bank=False, legacy_schedule=False):
    fields = "id name bookName balance {amountMicros currencyCode} "
    fields += (
        "transactionTitle moneyIn {amountMicros currencyCode} moneyOut {amountMicros currencyCode} "
        "entryKind entryDay dueDay amount {amountMicros currencyCode} paymentState memo reference companyId personId opportunityId"
        if kind in ("transactions", "ledgerEntries")
        else "accountGroup accountType"
    )
    fields = FIELDS.get(kind, fields)
    if legacy_schedule:
        fields = "id name entryKind frequency nextDay recordState"
    if legacy_bank:
        fields = "id name entryDay bankName partyName amount {amountMicros currencyCode} recordState"
        if kind == "ledgerBankLines":
            fields += " balance {amountMicros currencyCode}"
    query = (
        "query ($after:String){"
        + kind
        + f"(first:{READ_PAGE_SIZE}, after:$after)" + "{edges{node{"
        + fields
        + "}}pageInfo{hasNextPage endCursor}}}"
    )
    rows = {}
    seen = set()
    cursor = None
    while True:
        page = request(
            "POST", "graphql", dict(query=query, variables={"after": cursor})
        )[kind]
        cursor = workspace.next_cursor(page, seen)
        for e in page["edges"]:
            row = e["node"]
            for k in CURRENCY_FIELDS:
                if k not in row:
                    continue
                if (row[k] or {}).get("amountMicros") is None:
                    row[k] = None
                else:
                    row[k]["amountMicros"] = str(row[k]["amountMicros"])
            for k in ("memo", "reference", "bankDescription", "category", "partyName"):
                if k in row:
                    row[k] = row[k] or ""
            rows[row["id"]] = row
        if cursor is None:
            return rows


def _publish_collection(kind, rows):
    """Yield acknowledged writes so an interrupted batch keeps its count."""
    try:
        old = existing(kind)
    except ValueError as error:
        # An older offline workspace can still publish its original fields.
        # Never fall back on transport, permission or other data errors.
        if kind == "ledgerSchedules" and 'Cannot query field "amount"' in str(error):
            old = existing(kind, legacy_schedule=True)
            rows = [{k: v for k, v in row.items() if k != "amount"} for row in rows]
        elif kind in ("ledgerBankLines", "ledgerReconciliationLines") and re.search(
            r'Cannot query field "bankDescription"', str(error)
        ):
            old = existing(kind, legacy_bank=True)
            rows = [row.copy() for row in rows]
            for row in rows:
                row["partyName"] = row["partyName"] or row["bankDescription"]
                for column in ("bankDescription","spent","received","category"):
                    row.pop(column)
        else:
            raise
    # Use Twenty's native batch endpoint on initial import. On retry
    # deterministic IDs exclude any batches already committed.
    missing = [row for row in rows if row["id"] not in old]
    for start in range(0, len(missing), CREATE_BATCH_SIZE):
        chunk = missing[start:start + CREATE_BATCH_SIZE]
        if len(chunk) == 1:
            request("POST", "rest/" + kind, chunk[0])
        else:
            result = request("POST", "rest/batch/" + kind + "?fields=id", chunk)
            created = result["create" + kind[0].upper() + kind[1:]]
            if {x["id"] for x in created} != {x["id"] for x in chunk}:
                raise ValueError("Incomplete batch returned by OwnBook")
        yield len(chunk)
    for row in rows:
        ident = row["id"]
        if ident in old:
            diff = update_fields(old[ident], row)
            if diff:
                request("PATCH", "rest/" + kind + "/" + ident, diff)
                yield 1


def sync(path):
    with LOCK:
        book = snapshot(path)
        # Resolve linked roles exactly as the detail and report views do. Only
        # the transient snapshot changes. Keep original document names on disk.
        if any(contact.get("crm_id") for contact in book.get("contacts", ())):
            crm.attach_directory(book, crm.directory())
        records = project(path.stem, book)
        changed = 0
        retried = False
        for kind, rows in records.items():
            if not rows:
                continue
            if kind == "transactions":
                kind = transaction_collection()
            while True:
                try:
                    for count in _publish_collection(kind, rows):
                        changed += count
                    break
                except NativeTransportError:
                    if retried:
                        raise
                    # A lost response can hide a committed POST. Re-read this
                    # collection before sending only missing IDs and changes.
                    retried = True
        # Publish history before enabling review tasks. If initial sync was
        # interrupted, the next successful refresh finishes this one-time step.
        business = workspace.active.get()
        if business is not None:
            pending = business.root / "workflow-setup.pending"
            if pending.is_file() and pending.read_text() == path.stem:
                from twenty.accounting_workflows import activate

                business.session()
                activate(business.query)
                pending.rename(business.root / "workflow-setup.complete")
        return changed


if __name__ == "__main__":
    for path in sorted((KEY.parent / "workspaces").glob("*.sqlite")):
        if re.fullmatch("[0-9a-f]{32}", path.stem):
            # Additional workspaces refresh on their own launch.
            if (KEY.parent/"businesses"/path.stem).exists():continue
            if (KEY.parent/"primary-book").exists():workspace.lookup(path.stem)
            print(path.stem, sync(path), "records refreshed")
