"""Evidence for document balances lives alongside, never inside, the posting amounts."""

import json
from collections import Counter, defaultdict
import credit_groups as credits

from migration import cents, require

# Provider exports call a customer receipt a Payment. Translate only when
# entering a working book, where Payment means an outgoing bill payment.
TARGET = credits.CHARGE
WORKING_PAYMENT = {"Payment": "Receipt", "BillPayment": "Payment"}
WORKING_TARGET = {WORKING_PAYMENT[kind]: doc for kind, doc in TARGET.items()}
DOCUMENTS = set(TARGET) | set(TARGET.values())


def local_id(value):
    """Accept only positive SQLite keys or their digit strings, never source IDs."""
    if isinstance(value, str) and 0 < len(value) <= 19 and value.isascii() and value.isdigit():
        value = int(value)
    require(type(value) is int and 0 < value < 2**63, "Choose a valid book record")
    return value


def save_applications(conn, payment, targets, day):
    """One row per document per command. Later applications are separate events."""
    payment = local_id(payment)
    seen = set()
    rows = []
    for target, amount in targets:
        target = local_id(target)
        require(target not in seen, "Remove the duplicate document from this payment")
        require(type(amount) is int and amount > 0, "Invalid payment allocation")
        seen.add(target)
        rows.append((payment, target, amount, day))
    if rows:
        conn.exec_driver_sql("INSERT INTO applied VALUES(?,?,?,?)", rows)


def verify_links(controls, rows):
    from qbo_inventory import sale_proof, verify_sale

    groups = defaultdict(list)
    kinds = DOCUMENTS | (
        set(credits.CREDIT_TARGET) if "creditGroups" in controls else set()
    )
    for row in rows:
        if row[3] in kinds:
            groups[row[1]].append(row)
    docs = controls["documents"]
    require(
        isinstance(docs, dict) and set(docs) == set(groups),
        "Document coverage mismatch",
    )
    applications = controls.get("creditGroups", {})
    paid = credits.verify(applications, docs, {r[1]: r[2] for r in rows})
    reconciled = Counter()
    for key, doc in docs.items():
        group = groups[key]
        kind = group[0][3]
        require(
            doc["kind"] == kind
            and doc["reference"] == group[0][4]
            and doc["party_id"]
            and doc["party"]
            and all(r[5] == doc["party"] for r in group),
            f"Wrong party or document reference for {key}",
        )
        total = cents(doc["amount"])
        expected = sum(r[8] for r in group)
        proof = sale_proof(controls, key)
        if proof:
            require(kind == proof["kind"], "Inventory document type mismatch")
            expected = verify_sale(key, proof, [(r[7], r[8] - r[9]) for r in group])
        require(
            total > 0 and total == expected,
            f"Document amount mismatch for {key}",
        )
        if settlement := doc.get("reportSettlement"):
            value = cents(settlement["amount"])
            report = "OpenInvoices" if kind in ("Invoice", "Payment", "CreditMemo") else "UnpaidBills"
            require(
                "qbo" in controls and settlement["through"] == controls["through"]
                and settlement["report"] == report and 0 < value <= total
                and not doc.get("applied") and key not in applications,
                "Invalid report settlement for " + key,
            )
            charge = kind in TARGET.values()
            reconciled[report, doc["party_id"], doc["party"]] += value if charge else -value
            if charge:
                paid[key] += value
            else:
                require(value == total and cents(doc["unapplied"]) == 0,
                        "Unresolved payment or credit " + key)
            continue
        if kind not in TARGET:
            require(not doc.get("applied"), f"Unexpected outgoing allocations on {key}")
            continue
        if "source_memos" in doc:
            require(
                [r[6] for r in group] == doc["source_memos"],
                f"Payment reference mismatch for {key}",
            )
        unapplied = cents(doc["unapplied"])
        require(0 <= unapplied <= total, f"Invalid unapplied amount for {key}")
        if key in applications:
            continue
        used = set()
        for link in doc["applied"]:
            target = link["target"]
            other = docs.get(target)
            require(
                other
                and other["kind"] == TARGET[kind]
                and target not in used
                and other["reference"] == link["reference"],
                f"Wrong or duplicate document link for {key}",
            )
            require(
                other["party_id"] == doc["party_id"] and other["party"] == doc["party"],
                f"Payment crosses parties for {key}",
            )
            value = cents(link["amount"])
            require(value > 0, f"Invalid payment allocation for {key}")
            paid[target] += value
            used.add(target)
            unapplied += value
        require(unapplied == total, f"Payment allocations do not match {key}")
    require(not any(reconciled.values()), "Report settlement crosses parties or does not balance.")
    for key, doc in docs.items():
        if doc["kind"] in TARGET.values():
            balance = cents(doc["balance"])
            require(
                0 <= balance == cents(doc["amount"]) - paid[key],
                f"Open balance mismatch for {key}",
            )


def tables(controls):
    docs = controls["documents"]
    documents = [
        (
            key,
            d["kind"],
            d["reference"],
            d["party_id"],
            d["party"],
            cents(d["amount"]),
            cents(d["balance"] if d["kind"] in TARGET.values() else d["unapplied"]),
        )
        for key, d in docs.items()
    ]
    links = [
        (key, l["target"], cents(l["amount"]))
        for key, d in docs.items()
        for l in d.get("applied", [])
    ]
    return documents, links


def save(conn, controls):
    docs, links = tables(controls)
    conn.exec_driver_sql("""CREATE TABLE source_documents (
        txn TEXT PRIMARY KEY, kind TEXT, reference TEXT, party_id TEXT, party TEXT,
        amount_cents INTEGER, remaining_cents INTEGER)""")
    conn.exec_driver_sql("""CREATE TABLE payment_allocations (
        payment TEXT REFERENCES source_documents, target TEXT REFERENCES source_documents,
        amount_cents INTEGER, PRIMARY KEY(payment,target))""")
    if "creditGroups" in controls:
        conn.exec_driver_sql(
            "CREATE TABLE source_credit_groups (payment TEXT PRIMARY KEY, payload TEXT NOT NULL)"
        )
        for uid, g in controls["creditGroups"].items():
            conn.exec_driver_sql(
                "INSERT INTO source_credit_groups VALUES (?,?)",
                (uid, json.dumps(g, sort_keys=True)),
            )
    if docs:
        conn.exec_driver_sql("INSERT INTO source_documents VALUES(?,?,?,?,?,?,?)", docs)
    if links:
        conn.exec_driver_sql("INSERT INTO payment_allocations VALUES(?,?,?)", links)


def check_saved(db, controls):
    if "creditGroups" in controls:
        require(
            dict(db.execute("SELECT payment,payload FROM source_credit_groups"))
            == {
                uid: json.dumps(g, sort_keys=True)
                for uid, g in controls["creditGroups"].items()
            },
            "Saved credit applications differ from source",
        )
    docs, links = tables(controls)
    require(
        Counter(db.execute("SELECT * FROM source_documents")) == Counter(docs)
        and Counter(db.execute("SELECT * FROM payment_allocations")) == Counter(links),
        "Saved document or payment link differs from source",
    )
