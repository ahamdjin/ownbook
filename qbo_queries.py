"""Recheck source query evidence independently of the derived transaction files."""

import re

from migration import require
from qbo_reads import digest

ALIASES = {
    "CreditCardPayment": "CreditCardPaymentTxn",
    "ReimburseCharge": "ReimburseCarge",
}
PAGING = {"startPosition", "maxResults", "totalCount"}


def aliases(name):
    return {name, ALIASES.get(name, name)}


def total(value):
    require(type(value) is int and value >= 0, "Invalid QuickBooks record count")
    return value


def count_result(page):
    require(
        isinstance(page, dict) and set(page) <= PAGING and "totalCount" in page,
        "No separate record count returned",
    )
    return total(page["totalCount"])


def page_proof(name, body):
    """Keep only a compact digest of each original page while reading the archive."""
    if not isinstance(body, dict) or "Fault" in body:
        return None
    page = body.get("QueryResponse")
    if not isinstance(page, dict):
        return None
    keys = set(page) - PAGING
    found = keys & aliases(name)
    if keys and len(found) != 1:
        return None
    rows = page[next(iter(found))] if found else []
    if not isinstance(rows, list):
        return None
    return (
        {k: page[k] for k in PAGING if k in page},
        bool(keys),
        len(rows),
        digest(rows),
    )


def verify_pages(name, info, items, raw, where):
    """Check physical order, filter, count and contents before any date filtering."""
    error = f"{name} does not match the original QuickBooks query"
    offset = 1
    checked = 0
    expected = None
    separate = None
    used = set()
    last_size = None
    require(not info.get("repeatedRows"), error)
    for entry in info["responses"]:
        path = entry["path"]
        # PDF recovery appends single-record version checks to this same log.
        if "query" not in entry["params"]:
            continue
        query = entry["params"]["query"]
        require(
            path.endswith("-" + name + ".json") and path not in used and path in raw,
            error,
        )
        used.add(path)
        proof = raw[path]
        if query == f"SELECT COUNT(*) FROM {name}{where}":
            # A rejected or incomplete count is only a warning. A successful
            # count must have its own stored response, even for an empty list.
            if proof and not proof[1] and "totalCount" in proof[0]:
                try:
                    separate = count_result(proof[0])
                except ValueError:
                    continue
            continue
        prefix = f"SELECT * FROM {name}{where} STARTPOSITION {offset} MAXRESULTS "
        require(
            query.startswith(prefix)
            and re.fullmatch(r"[1-9][0-9]*", query[len(prefix) :]),
            error,
        )
        if proof is None:
            # Truncated JSON may precede a retry. The retry must use the same offset.
            continue
        meta, _, size, fingerprint = proof
        last_size = size
        require(
            meta.get("startPosition", offset) == offset
            and meta.get("maxResults", size) == size
            and size <= int(query[len(prefix) :])
            and fingerprint == digest(items[offset - 1 : offset - 1 + size]),
            error,
        )
        if "totalCount" in meta:
            value = total(meta["totalCount"])
            require(expected in (None, value), error)
            expected = value
        checked += 1
        offset += size
    require(
        all(
            path in used
            for path, proof in raw.items()
            if proof is not None and path.endswith("-" + name + ".json")
        ),
        error,
    )
    if info.get("countMethod") == "unavailable" and expected is None:
        require(last_size == 0, error)
    if separate is not None:
        require(expected in (None, separate), error)
        expected = separate
    require(
        checked
        and offset - 1 == len(items) == info["count"]
        and expected == info.get("sourceCount")
        and (expected is None or expected == len(items))
        and (info.get("countMethod") == "query") == (separate is not None),
        error,
    )
