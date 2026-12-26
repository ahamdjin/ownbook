"""Read-only lookups against the local Twenty instance. Never send books to CRM."""

import http.client
import threading
import time
import workspace
import json
from decimal import Decimal
from pathlib import Path

KEY = Path(__file__).parent / "data/twenty.key"
FIELDS = {
    "companies": "name address { addressStreet1 addressStreet2 addressCity addressState addressPostcode addressCountry }",
    "people": "name { firstName lastName } emails { primaryEmail }",
    "opportunities": "name stage amount { amountMicros currencyCode } company { id name } pointOfContact { id name { firstName lastName } }",
}


def person_name(record):
    name = record.get("name") or {}
    return " ".join(filter(None, [name.get("firstName"), name.get("lastName")]))


def simplify(kind, row):
    base = {"source": kind, "uid": row["id"], "name": row.get("name") or ""}
    if kind == "companies":
        a = row.get("address") or {}
        return dict(
            base,
            address=", ".join(
                filter(
                    None,
                    (
                        a.get("address" + k)
                        for k in (
                            "Street1",
                            "Street2",
                            "City",
                            "State",
                            "Postcode",
                            "Country",
                        )
                    ),
                )
            ),
        )
    if kind == "people":
        return dict(
            base,
            name=person_name(row),
            email=(row.get("emails") or {}).get("primaryEmail") or "",
        )
    value = row.get("amount") or {}
    company = row.get("company") or {}
    person = row.get("pointOfContact") or {}
    micros = value.get("amountMicros")
    amount = Decimal(str(micros)).scaleb(-6) if micros is not None else None
    valid = (
        amount is not None
        and amount > 0
        and value.get("currencyCode") == "USD"
        and amount == amount.quantize(Decimal(".01"))
    )
    return dict(
        base,
        stage=row.get("stage"),
        party=company.get("name") or person_name(person),
        company=company.get("id"),
        person=person.get("id"),
        amount=format(amount, ".2f") if valid else None,
    )


def lookup(kind, cursor=None):
    if kind not in FIELDS or (cursor and len(cursor) > 1024):
        raise ValueError("Invalid OwnBook lookup")
    query = (
        "query ($after:String) {"
        + kind
        + "(first:50,after:$after) { edges { node { id "
        + FIELDS[kind]
        + " } } pageInfo {hasNextPage endCursor} } }"
    )
    # Fixed loopback endpoint, no environment proxy and no redirect following.
    port,key_file=workspace.target(KEY)
    conn = http.client.HTTPConnection("127.0.0.1", port, timeout=6)
    try:
        conn.request(
            "POST",
            "/graphql",
            json.dumps({"query": query, "variables": {"after": cursor}}),
            {
                "Content-Type": "application/json",
                "Authorization": "Bearer " + key_file.read_text().strip(),
            },
        )
        res = conn.getresponse()
        if res.status != 200:
            raise OSError()
        payload = json.load(res)
        if payload.get("errors"):
            raise OSError()
        result = payload["data"][kind]
        following = workspace.next_cursor(result, {cursor})
        return {
            "rows": [simplify(kind, item["node"]) for item in result["edges"]],
            "next": following,
        }
    except (OSError, http.client.HTTPException, KeyError, TypeError, ValueError) as exc:
        raise ValueError(
            "Could not read OwnBook. Check the local server and Accounting lookup key."
        ) from exc
    finally:
        conn.close()


def directory():
    """People and Companies are the master directory. Roles live with each book."""
    rows = {}
    for source in ("companies", "people"):
        cursor = None
        seen = set()
        while True:
            result = lookup(source, cursor)
            for row in result["rows"]:
                if row["name"].strip():
                    rows[f"{source}:{row['uid']}"] = row
            cursor = result["next"]
            if not cursor:
                break
            if cursor in seen:
                raise ValueError("Invalid directory pagination")
            seen.add(cursor)
    return rows


class DirectoryReads:
    """Share a dashboard refresh across frames of one book. Writes always read live."""

    def __init__(self):
        self._lock = threading.Lock()
        self._expires = 0
        self._rows = None

    def read(self):
        with self._lock:
            if self._rows is None or time.monotonic() >= self._expires:
                # Only a complete read can replace the snapshot. Never extend
                # the window on a hit or return stale names after a failure.
                self._rows = directory()
                self._expires = time.monotonic() + 1
            return self._rows


def attach_directory(book, rows):
    by_id = {}
    for c in book["contacts"]:
        key = f"{c.get('crm_source')}:{c.get('crm_id')}"
        if key in rows:
            row = rows[key]
            c.update(
                name=row["name"],
                email=row.get("email", ""),
                address=row.get("address", ""),
            )
            by_id[c["id"]] = row["name"]
        elif c.get("crm_id"):
            c["unavailable"] = True
    for a in book["acts"]:
        if a["contact"] in by_id:
            a["party"] = by_id[a["contact"]]
    book["directory"] = sorted(rows.values(), key=lambda row: row["name"].casefold())
    return book


def read_local(path, query=None):
    """Only fixed local Twenty endpoints, using the existing directory read role."""
    port,key_file=workspace.target(KEY)
    conn = http.client.HTTPConnection("127.0.0.1", port, timeout=6)
    try:
        conn.request("POST" if query else "GET", path, json.dumps(query) if query else None,
                     {"Authorization": "Bearer " + key_file.read_text().strip(), "Content-Type": "application/json"})
        response = conn.getresponse()
        if response.status != 200:
            raise ValueError()
        payload = json.load(response)
        if payload.get("errors"):
            raise ValueError()
        return payload["data"]
    except (OSError, http.client.HTTPException, KeyError, ValueError, TypeError) as exc:
        raise ValueError("OwnBook fields are unavailable. Check the directory connection.") from exc
    finally:
        conn.close()


def field_catalog():
    import re
    types = {"TEXT": "Text", "NUMBER": "Number", "DATE": "Date", "BOOLEAN": "Yes / No",
             "SELECT": "Text", "RATING": "Text"}
    result = []
    for obj in read_local("/rest/metadata/objects?limit=100"):
        kind = obj["namePlural"]
        if kind not in FIELDS or not obj.get("isActive"):
            continue
        for field in obj["fields"]:
            if (field.get("isSystem") or not field.get("isActive") or field["type"] not in types
                    or not re.fullmatch(r"[A-Za-z][_a-zA-Z0-9]*", field["name"])):
                continue
            result.append(dict(id=field["id"], object=kind, name=field["name"], label=field["label"],
                               type=types[field["type"]], custom=field.get("applicationId") != obj.get("applicationId")))
    return result


def field_values(kind, uid, definitions):
    """Resolve persisted field IDs against current metadata. Never query a client-supplied name."""
    import uuid
    if kind not in FIELDS:
        raise ValueError("Unknown directory object")
    uid = str(uuid.UUID(uid))
    mapped = {d["sourceId"]: d["id"] for d in definitions if d.get("sourceId") and d["active"]}
    fields = [f for f in field_catalog() if f["object"] == kind and f["id"] in mapped]
    if not fields:
        raise ValueError("No linked OwnBook fields are available for this record")
    projections = " ".join("f%d:%s" % (i, f["name"]) for i, f in enumerate(fields))
    query = "query ($id:UUID!) {" + kind + "(first:1,filter:{id:{eq:$id}}){edges{node{id " + projections + "}}}}"
    edges = read_local("/graphql", {"query": query, "variables": {"id": uid}})[kind]["edges"]
    if not edges or edges[0]["node"]["id"] != uid:
        raise ValueError("OwnBook record unavailable")
    values = {}
    for i, f in enumerate(fields):
        value = edges[0]["node"].get("f%d" % i)
        if value is not None and value != "":
            values[mapped[f["id"]]] = ("Yes" if value else "No") if isinstance(value, bool) else str(value)
    return values


def deals(uid=None, *, customer=None):
    """Read a single deal or all explicit automation requests in this workspace."""
    from uuid import UUID

    selector = (
        'id:{eq:"' + str(UUID(uid)) + '"}' if uid else "requestInvoiceDraft:{eq:true}"
    )
    if customer:
        kind, record_id = customer
        if kind not in ("people", "companies"):
            raise ValueError("Unknown customer type")
        field = "pointOfContactId" if kind == "people" else "companyId"
        selector = field + ':{eq:"' + str(UUID(record_id)) + '"}'
    query = (
        "query($after:String){opportunities(first:50,after:$after,filter:{"
        + selector
        + "}){edges{node{id "
        + FIELDS["opportunities"]
        + "}}pageInfo{hasNextPage endCursor}}}"
    )
    cursor = None
    seen = set()
    while True:
        page = read_local("/graphql", dict(query=query, variables={"after": cursor}))[
            "opportunities"
        ]
        cursor = workspace.next_cursor(page, seen)
        for edge in page["edges"]:
            yield simplify("opportunities", edge["node"])
        if cursor is None:
            return


def opportunity(uid):
    if not isinstance(uid, str) or not uid:
        raise ValueError("Select an opportunity")
    deal = next(deals(uid), None)
    if not deal:
        raise ValueError("Opportunity not found in this workspace")
    return deal


def deal_link(deal):
    return {
        "opportunityId": deal["uid"],
        "companyId": deal["company"],
        "personId": deal["person"],
    }
