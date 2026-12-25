"""Read QuickBooks credit applications as groups, never as new postings."""

from collections import Counter
from decimal import Decimal

from migration import cents, require

CREDIT = {"Payment": "CreditMemo", "BillPayment": "VendorCredit"}
CHARGE = {"Payment": "Invoice", "BillPayment": "Bill"}
CREDIT_TARGET = {CREDIT[k]: v for k, v in CHARGE.items()}


def money(n):
    return format(Decimal(n).scaleb(-2), ".2f")


def collect(entities):
    """Separate cash, credits consumed and open items reduced for each payment."""
    groups = {}
    used = Counter()
    for kind, credit in CREDIT.items():
        party = "CustomerRef" if kind == "Payment" else "VendorRef"
        for uid, raw in entities[kind].items():
            lines = raw.get("Line", [])
            if not any(
                link["TxnType"] == credit
                for line in lines
                for link in line.get("LinkedTxn", [])
            ):
                continue
            pid = raw[party]["value"]
            cash = cents(str(raw["TotalAmt"]))
            unapplied = cents(str(raw["UnappliedAmt"])) if kind == "Payment" else 0
            require(
                0 <= unapplied <= cash,
                "Invalid cash amount on credit application " + uid,
            )
            group = groups[uid] = dict(
                kind=kind,
                day=raw["TxnDate"],
                party=pid,
                cash=money(cash - unapplied),
                credits={},
                charges={},
            )
            for line in lines:
                links = line.get("LinkedTxn", [])
                require(len(links) == 1, "Ambiguous credit application " + uid)
                target = links[0]["TxnId"]
                entity = links[0]["TxnType"]
                require(
                    entity in (credit, CHARGE[kind]),
                    "Unsupported credit link on " + uid,
                )
                other = entities[entity].get(target)
                require(
                    other and other[party]["value"] == pid,
                    "Unknown credit document or wrong party on " + uid,
                )
                values = group["credits" if entity == credit else "charges"]
                value = cents(str(line["Amount"]))
                require(
                    value > 0 and target not in values,
                    "Duplicate or invalid credit application " + uid,
                )
                values[target] = money(value)
                if entity == credit:
                    used[target] += value
            require(
                group["charges"]
                and sum(map(cents, group["charges"].values()))
                == cash - unapplied + sum(map(cents, group["credits"].values())),
                "Credit and payment allocations do not match " + uid,
            )
    return groups, used


def credit_balance(raw, used, doc):
    remaining = cents(doc["amount"]) - used
    require(remaining >= 0, "Credit over-applied " + raw["Id"])
    evidence = [
        key for key in ("RemainingCredit", "Balance") if raw.get(key) is not None
    ]
    require(
        all(cents(str(raw[k])) == remaining for k in evidence),
        "Open credit balance mismatch for " + raw["Id"],
    )
    doc.update(
        unapplied=money(remaining), balanceSource="source" if evidence else "calculated"
    )


def verify(groups, docs, posting_days):
    """Independently validate the normalized group against source documents."""
    consumed = Counter()
    for uid, g in groups.items():
        kind = g["kind"]
        cash = cents(g["cash"])
        require(cash >= 0 and g["credits"] and g["charges"], "Incomplete credit group")
        expected = {CREDIT[kind]: g["credits"], CHARGE[kind]: g["charges"]}
        if uid in posting_days:
            payment = docs.get(uid)
            require(
                payment
                and payment["kind"] == kind
                and not payment.get("applied")
                and payment["party_id"] == g["party"]
                and posting_days[uid] == g["day"]
                and cents(payment["amount"]) - cents(payment["unapplied"]) == cash,
                "Posted payment differs from credit group",
            )
        else:
            require(cash == 0 and uid not in docs, "Missing posted cash payment")
        for entity, links in expected.items():
            for target, amount in links.items():
                d = docs.get(target)
                require(
                    d
                    and d["kind"] == entity
                    and d["party_id"] == g["party"]
                    and cents(amount) > 0,
                    "Wrong credit group member",
                )
                consumed[target] += cents(amount)
        require(
            sum(map(cents, g["charges"].values()))
            == cash + sum(map(cents, g["credits"].values())),
            "Unbalanced credit group",
        )
    for uid, d in docs.items():
        if d["kind"] in CREDIT_TARGET:
            if d.get("reportSettlement"):
                consumed[uid] += cents(d["reportSettlement"]["amount"])
            require(
                0 <= cents(d["unapplied"]) == cents(d["amount"]) - consumed[uid],
                "Credit balance mismatch " + uid,
            )
    return consumed


def decorate(conn, acts):
    """Apply stored bundles once when reading a book. Never split a many-to-many group arbitrarily."""
    import json

    if not conn.exec_driver_sql(
        "SELECT 1 FROM sqlite_master WHERE name='source_credit_groups' AND type='table'"
    ).first():
        return
    by_source = {a["num"]: a for a in acts if a["imported"]}
    identity = {
        r[0]: r[1]
        for r in conn.exec_driver_sql("SELECT txn,party_id FROM source_documents")
    }
    for uid, payload in conn.exec_driver_sql(
        "SELECT payment,payload FROM source_credit_groups ORDER BY payment"
    ):
        group = json.loads(payload)
        kind = group["kind"]
        cash = cents(group["cash"])
        require(
            group["credits"]
            and group["charges"]
            and cash >= 0
            and sum(map(cents, group["charges"].values()))
            == cash + sum(map(cents, group["credits"].values())),
            "Stored credit group is unbalanced",
        )
        members = []
        for side, expected in [("credits", CREDIT[kind]), ("charges", CHARGE[kind])]:
            for key, amount in group[side].items():
                members.append((key, expected, cents(amount)))
        if cash:
            members.append((uid, "Receipt" if kind == "Payment" else "Payment", cash))
        contact = None
        for key, expected, amount in members:
            a = by_source[key]
            if contact is None:
                contact = a["contact"]
            require(
                a["kind"] == expected
                and identity[key] == group["party"]
                and a["contact"] == contact
                and 0 < amount <= a["balance"],
                "Invalid saved credit application",
            )
            a["balance"] -= amount
            a["links"].append(
                dict(
                    num=uid,
                    day=group["day"],
                    amount=amount,
                    label="Payment and credit" if cash else "Credit application",
                    members=[
                        dict(id=by_source[k]["id"], num=k, kind=t, amount=n)
                        for k, t, n in members
                        if k != key
                    ],
                )
            )
        if cash:
            require(by_source[uid]["day"] == group["day"], "Payment date mismatch")
    # Source balances reflect the migration date, before any new local applications.
    for key, amount, remaining in conn.exec_driver_sql(
        "SELECT txn,amount_cents,remaining_cents FROM source_documents"
    ):
        a = by_source[key]
        if a["kind"] in CREDIT_TARGET:
            require(
                a["balance"] == remaining and a["total"] == amount,
                "Stored credit differs from source balance",
            )


def summary(controls):
    if "creditGroups" not in controls:
        return None
    docs = controls["documents"]
    groups = controls["creditGroups"]
    return dict(
        applications=len(groups),
        creditOnly=sum(cents(g["cash"]) == 0 for g in groups.values()),
        used=money(
            sum(
                cents(value)
                for group in groups.values()
                for value in group["credits"].values()
            )
        ),
        calculated=[
            uid for uid, d in docs.items() if d.get("balanceSource") == "calculated"
        ],
        available={
            kind: money(
                sum(cents(d["unapplied"]) for d in docs.values() if d["kind"] == kind)
            )
            for kind in CREDIT_TARGET
        },
    )
