"""Local UI management of the same book grants used by the REST API and CLI."""

import hashlib
import json
import re
import threading
import time

import accounting_api

lock = threading.Lock()
BOOK_SCOPES = ("read", "write", "delivery")


def active(folder, book):
    for path in (folder / ".api-keys").glob("*"):
        if not re.fullmatch("[a-f0-9]{64}", path.name) or path.is_symlink():
            continue
        try:
            row = json.loads(path.read_text())
            if (
                not isinstance(row, dict)
                or row.get("book") != book
                or row.get("scope") not in BOOK_SCOPES
            ):
                continue
            if int(row["expires"]) <= time.time():
                continue
        except (ValueError, TypeError, OSError, KeyError):
            continue
        # Keep both the token and its on-disk digest out of listings.
        ref = hashlib.sha256(path.name.encode()).hexdigest()[:24]
        yield (
            path,
            dict(
                id=ref,
                name=row.get("name") or "Command line key",
                scope=row["scope"],
                expires=row["expires"],
            ),
        )


def manage(folder, book, body):
    with lock:
        action = body.get("action")
        result = {}
        if action == "create":
            name, scope, days = (body.get(k) for k in ("name", "scope", "days"))
            if (
                not isinstance(name, str)
                or not 1 <= len(name.strip()) <= 60
                or not name.isprintable()
            ):
                raise ValueError("Enter a key name up to 60 characters.")
            if (
                scope not in BOOK_SCOPES
                or type(days) is not int
                or not 1 <= days <= 365
            ):
                raise ValueError(
                    "Choose a book permission and an expiration of 1 to 365 days."
                )
            if any(
                r["name"].casefold() == name.strip().casefold()
                for _, r in active(folder, book)
            ):
                raise ValueError("An active key already has that name.")
            result["token"] = accounting_api.issue(
                folder, book, scope, days, name=name.strip()
            )
        elif action == "revoke":
            path = next(
                (p for p, r in active(folder, book) if r["id"] == body.get("id")), None
            )
            if not path:
                raise ValueError("That key is no longer active in this book.")
            path.write_text("{}")
        elif action != "list":
            raise ValueError("Unknown key action.")
        result["keys"] = sorted(
            (r for _, r in active(folder, book)), key=lambda r: r["name"].casefold()
        )
        return result
