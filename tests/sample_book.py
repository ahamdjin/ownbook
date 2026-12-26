"""Synthetic entries for explicit tests only. Never included in release payloads."""
from datetime import date, timedelta

from operations import chart, contact, initialize, post, repeat, transaction


def initialize_sample(folder, name):
    key = initialize(folder, name, sample=True)
    with transaction(folder / (key + ".sqlite"), True) as (conn, session):
        seed(conn, session)
    return key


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
