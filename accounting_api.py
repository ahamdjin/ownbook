"""Loopback REST access for local integrations. Keep posting in operations.mutate."""

import argparse
import hashlib
import json
import os
import re
import secrets
import tempfile
import time
from pathlib import Path

from fastapi import APIRouter, HTTPException, Query, Response
from fastapi.openapi.utils import get_openapi

import delivery
import operations

BASE = "/api/v1"
BOOK = "/books/{key}"
RESOURCES = {
    "invoices": "Invoice",
    "bills": "Bill",
    "receipts": "Receipt",
    "bill-payments": "Payment",
    "sales-receipts": "Sale",
    "expenses": "Expense",
    "journal-entries": "Journal",
}
COLLECTIONS = {
    "transactions": "acts",
    "accounts": "accounts",
    "contacts": "contacts",
    "jobs": "jobs",
    "drafts": "drafts",
    "source-forms": "sourceForms",
    "opening-stock": "openingStock",
    "stock-counts": "stockCounts",
    "stock-position": "stockPosition",
    "source-employees": "sourceEmployees",
    "source-time": "sourceTime",
    "statements": "statements",
    "recurring": "schedules",
    "products": "products",
    "custom-fields": "customFields",
    "budgets": "budgets",
    "loans": "loans",
    "holdings": "holdings",
    "trades": "trades",
}
ACTIONS = (
    "account",
    "apply",
    "importProducts",
    "stockCount",
    "budget",
    "company",
    "contact",
    "correct",
    "customField",
    "draft",
    "editDocument",
    "import",
    "instalment",
    "invoiceCustomer",
    "invoiceSettings",
    "job",
    "linkParty",
    "loan",
    "mark",
    "post",
    "product",
    "quote",
    "reconcile",
    "reopen",
    "run",
    "schedule",
    "settle",
    "syncViews",
    "toggle",
    "trade",
)
DELIVERY_COMMANDS = (
    "gmail",
    "stripe",
    "disconnect",
    "schedule",
    "preview",
    "createLink",
    "clearLink",
    "deactivate",
    "send",
    "enroll",
    "pause",
    "resolve",
)
SCOPES = ("read", "write", "delivery", "provision")


def issue(folder, book, scope="read", days=30, *, name=None):
    if scope not in SCOPES or not 1 <= days <= 365:
        raise ValueError("Invalid scope or expiration")
    if scope == "provision":
        if book != "setup":
            raise ValueError("Provision keys require setup as the target")
    elif (
        not re.fullmatch("[0-9a-f]{32}", book)
        or not (folder / (book + ".sqlite")).is_file()
    ):
        raise ValueError("Unknown book")
    secret = secrets.token_urlsafe(36)
    home = folder / ".api-keys"
    home.mkdir(mode=0o700, exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=home, mode="w", delete=False) as temp:
        json.dump(
            {
                "book": book,
                "scope": scope,
                "expires": int(time.time()) + days * 86400,
                **({"name": name} if name else {}),
            },
            temp,
        )
    os.replace(temp.name, home / hashlib.sha256(secret.encode()).hexdigest())
    return secret


def authorize(folder, request):
    header = request.headers.get("authorization", "")
    if not re.fullmatch(r"Bearer [a-zA-Z0-9_-]{48}", header):
        return 401
    try:
        token = hashlib.sha256(header[7:].encode()).hexdigest()
        grant = json.loads((folder / ".api-keys" / token).read_text())
        if grant["expires"] <= time.time():
            return 401
        scope = grant["scope"]
        book = grant["book"]
    except (OSError, ValueError, KeyError, TypeError):
        return 401
    route = request.url.path[len(BASE) :].rstrip("/")
    if route.endswith("/access-keys"):
        return 403
    if route == "/openapi.json" and request.method == "GET":
        return 200
    if scope == "provision":
        return 200 if route == "/books" or route.startswith("/imports/") else 403
    if (
        scope not in SCOPES
        or not route.startswith("/books/" + book + "/")
        and route != "/books/" + book
    ):
        return 403
    if not (folder / (book + ".sqlite")).is_file():
        return 404
    if request.method == "GET":
        return 200
    if request.method != "POST":
        return 403
    suffix = route[len("/books/" + book) :]
    if suffix == "/preview":
        return 200
    if suffix == "/delivery":
        return 200 if scope == "delivery" else 403
    return 200 if scope == "write" else 403


def mount(app, port, path, view, write, handlers):
    router = APIRouter(prefix=BASE)
    # Reuse the same handlers, validation, transaction guard and publication step
    # as the UI. Browser session tickets are deliberately not an API operation.
    for method, route, handler in handlers:
        router.add_api_route(route, handler, methods=[method])

    @router.get(BOOK + "/resources")
    def resources(key: str):
        return {
            "collections": list(COLLECTIONS) + list(RESOURCES),
            "transactionKinds": RESOURCES,
            "actions": ACTIONS,
            "deliveryCommands": DELIVERY_COMMANDS,
            "previews": ["invoiceQuote", "loan", "bank", "importProducts"],
            "idempotency": "Send request (unique string) and version (current company.version) for each ledger mutation",
            "amounts": "Decimal strings on input, integer cents in posted totals",
        }

    @router.get(BOOK + "/reports")
    def reports(key: str, start: str | None = None, end: str | None = None):
        return operations.snapshot(path(key), start, end)["reports"]

    @router.get(
        BOOK + "/invoices/{ident}/pdf",
        response_class=Response,
        responses={200: {"content": {"application/pdf": {}}}},
    )
    def pdf(key: str, ident: int):
        invoice = next(
            (
                x
                for x in operations.snapshot(path(key))["acts"]
                if x["kind"] == "Invoice" and x["id"] == ident
            ),
            None,
        )
        if not invoice:
            raise HTTPException(404, "Invoice not found")
        for f in invoice["detail"].get("sourceFiles", []):
            if (
                invoice.get("imported")
                and f.get("rendered")
                and f.get("mime") == "application/pdf"
            ):
                with operations.book.readonly(path(key)) as db:
                    row = db.execute(
                        "SELECT content FROM invoice_files WHERE id=? AND mime='application/pdf'",
                        (f["id"],),
                    ).fetchone()
                if not row or hashlib.sha256(row[0]).hexdigest() != f["id"]:
                    raise HTTPException(422, "Damaged imported PDF")
                return Response(
                    row[0],
                    media_type="application/pdf",
                    headers={
                        "Content-Disposition": f"attachment; filename=invoice-{ident}.pdf"
                    },
                )
        if not invoice["detail"].get("invoice"):
            raise HTTPException(422, "Invoice has no saved print layout")
        return Response(
            delivery.pdf(path(key), ident, port),
            media_type="application/pdf",
            headers={
                "Content-Disposition": f'attachment; filename="invoice-{ident}.pdf"'
            },
        )

    def rows(key, resource):
        if resource not in RESOURCES and resource not in COLLECTIONS:
            raise HTTPException(404, "Unknown resource")
        book = view(key) if resource == "contacts" else operations.snapshot(path(key))
        if resource in RESOURCES:
            return book, [a for a in book["acts"] if a["kind"] == RESOURCES[resource]]
        return book, book[COLLECTIONS[resource]]

    @router.get(BOOK + "/{resource}")
    def collection(
        key: str,
        resource: str,
        limit: int = Query(50, ge=1, le=500),
        offset: int = Query(0, ge=0),
    ):
        book, items = rows(key, resource)
        return {
            "data": items[offset : offset + limit],
            "total": len(items),
            "version": book["company"]["version"],
        }

    @router.get(BOOK + "/{resource}/{ident}")
    def record(key: str, resource: str, ident: str):
        book, items = rows(key, resource)
        if resource == "budgets":
            items = [dict(x, id=f"{x['month']}:{x['account']}") for x in items]
        item = next((x for x in items if "id" in x and str(x["id"]) == ident), None)
        if item is None:
            raise HTTPException(404, "Record not found")
        return {"data": item, "version": book["company"]["version"]}

    @router.post(BOOK + "/{resource}")
    def save(key: str, resource: str, p: dict):
        """Supply the current book version and a unique request ID. Reuse both for retries."""
        if resource in RESOURCES:
            kind = RESOURCES[resource]
            if p.get("kind", kind) != kind or p.get("op", "post") != "post":
                raise HTTPException(422, "Transaction type mismatch")
            p = dict(p, kind=kind, op="post")
        elif resource == "drafts":
            if p.get("op", "draft") != "draft":
                raise HTTPException(422, "Expected a draft")
            p = dict(p, op="draft")
        elif resource != "actions" or p.get("op") not in ACTIONS:
            raise HTTPException(422, "Unknown accounting action")
        if p["op"] != "syncViews" and (
            type(p.get("version")) is not int
            or not isinstance(p.get("request"), str)
            or not p["request"].strip()
        ):
            raise HTTPException(422, "Supply version and request")
        return write(key, p)

    schema = get_openapi(
        title="OwnBook local accounting", version="1.0", routes=router.routes
    )
    schema.setdefault("components", {})["securitySchemes"] = {
        "localKey": {"type": "http", "scheme": "bearer"}
    }
    schema["security"] = [{"localKey": []}]
    schema["info"]["description"] = (
        "Local workspace integration. Read /resources for command names. Ledger writes require a unique request ID and the current company.version."
    )
    for uri, methods in schema["paths"].items():
        for method, operation in methods.items():
            for field in operation.get("parameters", []):
                if field["name"] == "resource":
                    field["schema"]["enum"] = list(RESOURCES) + (
                        list(COLLECTIONS) if method == "get" else ["actions", "drafts"]
                    )
            if method != "post":
                continue
            if "/imports/restore/" in uri:
                operation["requestBody"] = {
                    "required": True,
                    "content": {
                        "application/zip": {
                            "schema": {"type": "string", "format": "binary"}
                        }
                    },
                }
                continue
            body = operation["requestBody"]["content"]["application/json"]["schema"]
            if uri.endswith("/{resource}"):
                body.update(
                    properties={
                        "request": {"type": "string", "maxLength": 100},
                        "version": {"type": "integer"},
                        "op": {"type": "string", "enum": list(ACTIONS)},
                        "kind": {"type": "string", "enum": list(RESOURCES.values())},
                    }
                )
            elif uri.endswith("/delivery"):
                body.update(
                    required=["op", "revision"],
                    properties={
                        "op": {"type": "string", "enum": list(DELIVERY_COMMANDS)},
                        "revision": {"type": "integer"},
                        "version": {"type": "integer"},
                    },
                )

    @router.get("/openapi.json", include_in_schema=False)
    def specification():
        return schema

    app.include_router(router)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(
        description="Manage a local OwnBook integration key"
    )
    parser.add_argument(
        "book", help="Book ID, or setup for workspace provisioning only"
    )
    parser.add_argument("--scope", choices=SCOPES, default="read")
    parser.add_argument("--days", type=int, default=30)
    parser.add_argument(
        "--revoke", action="store_true", help="Read the key to revoke from stdin"
    )
    args = parser.parse_args()
    folder = Path(__file__).resolve().parent / "data/workspaces"
    if args.revoke:
        token = hashlib.sha256(input().strip().encode()).hexdigest()
        f = folder / ".api-keys" / token
        if not f.is_file() or json.loads(f.read_text())["book"] != args.book:
            parser.error("Key not found")
        f.write_text("{}")
    else:
        print(issue(folder, args.book, args.scope, args.days))
