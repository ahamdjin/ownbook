"""Extra single-company workflows. All money is posted through the existing engine."""

import json
import re
from collections import Counter
from datetime import date
from decimal import ROUND_HALF_UP, Decimal

import operations as o
from relationships import local_id
from migration import require

SCHEMA = """
CREATE TABLE IF NOT EXISTS corrections(original INTEGER PRIMARY KEY REFERENCES activity, offset_id INTEGER UNIQUE REFERENCES activity, mode TEXT, reason TEXT);
CREATE TABLE IF NOT EXISTS jobs(id INTEGER PRIMARY KEY, contact INTEGER REFERENCES contacts, name TEXT COLLATE NOCASE, UNIQUE(contact,name));
CREATE TABLE IF NOT EXISTS budgets(month TEXT, account INTEGER REFERENCES account, amount INTEGER, PRIMARY KEY(month,account));
CREATE TABLE IF NOT EXISTS bank_imports(bank INTEGER REFERENCES account, fingerprint TEXT, activity INTEGER REFERENCES activity, PRIMARY KEY(bank,fingerprint),UNIQUE(bank,activity));
CREATE TABLE IF NOT EXISTS account_flags(bank INTEGER REFERENCES account, activity INTEGER REFERENCES activity, PRIMARY KEY(bank,activity));
CREATE TABLE IF NOT EXISTS holdings(id INTEGER PRIMARY KEY, kind TEXT, symbol TEXT, account INTEGER UNIQUE REFERENCES account, price TEXT, quoted TEXT, UNIQUE(kind,symbol));
CREATE TABLE IF NOT EXISTS trades(id INTEGER PRIMARY KEY, holding INTEGER REFERENCES holdings, activity INTEGER UNIQUE REFERENCES activity, qty INTEGER, cost INTEGER, gain INTEGER, day TEXT);
CREATE TABLE IF NOT EXISTS loans(id INTEGER PRIMARY KEY, name TEXT UNIQUE, account INTEGER UNIQUE REFERENCES account, bank INTEGER REFERENCES account, interest INTEGER REFERENCES account, terms TEXT, funding INTEGER REFERENCES activity);
CREATE TABLE IF NOT EXISTS instalments(loan INTEGER REFERENCES loans, n INTEGER, activity INTEGER UNIQUE REFERENCES activity, PRIMARY KEY(loan,n));
CREATE TABLE IF NOT EXISTS statement_history(seq INTEGER PRIMARY KEY, reason TEXT, record TEXT);
"""


def enabled(c):
    return bool(
        o.data(
            c, "SELECT 1 FROM sqlite_master WHERE type='table' AND name='corrections'"
        )
    )


def install(c):
    if not o.data(c, "SELECT 1 FROM pragma_table_info('schedules') WHERE name='last_posted'"):
        # Existing schedules stored the request and the resulting activity separately.
        # Reconstruct dates once inside the first write transaction. Some other
        # requests contain hashes instead of JSON, so only inspect JSON objects.
        c.exec_driver_sql("ALTER TABLE schedules ADD COLUMN last_posted TEXT")
        c.exec_driver_sql("""
            WITH history AS (
                SELECT CAST(json_extract(j.payload, '$.id') AS INTEGER) AS schedule,
                       max(substr(t.transaction_date, 1, 10)) AS last_day
                FROM actions j
                JOIN activity a ON a.id = j.result
                JOIN "transaction" t ON t.id = a.txn
                WHERE CASE WHEN json_valid(j.payload)
                      THEN json_extract(j.payload, '$.op') = 'run' END
                GROUP BY 1
            )
            UPDATE schedules SET last_posted = (
                SELECT last_day FROM history WHERE schedule = schedules.id
            )
        """)
    if not enabled(c):
        for query in SCHEMA.split(";"):
            if query.strip():
                c.exec_driver_sql(query)


def period(s, when):
    require(
        date(1900, 1, 1) <= when <= date.today(), "Choose a date between 1900 and today"
    )
    if s is None:
        return when.year != date.today().year
    P = o.PA.ReportingPeriod
    rows = s.query(P).all()
    y = when.year
    existing = next((p for p in rows if p.calendar_year == y), None)
    if not existing:
        existing = P(
            entity_id=s.entity.id,
            calendar_year=y,
            period_count=max(p.period_count for p in rows) + 1,
            status=P.Status.ADJUSTING,
        )
        s.add(existing)
        s.commit()
    require(existing.status != P.Status.CLOSED, "That accounting period is closed")
    return existing.status == P.Status.ADJUSTING


def decimal(v, digits=6):
    require(
        re.fullmatch(r"\d{1,10}(?:\.\d{1," + str(digits) + r"})?", str(v)),
        "Invalid decimal amount or precision",
    )
    return Decimal(str(v))


def rounded(n):
    return int(n.quantize(Decimal(1), rounding=ROUND_HALF_UP))


def dollars(n):
    return format(Decimal(n).scaleb(-2), ".2f")


def ensure_account(c, s, name, role):
    for i, a in o.chart(c).items():
        if a["name"].casefold() == name.casefold():
            require(a["role"] == role, f"{name} needs the account type {role}")
            return i
    return o.account(c, s, {"name": name, "role": role})


def validate_job(c, p, person):
    if p.get("job"):
        job = local_id(p["job"])
        r = o.one(c, "SELECT contact FROM jobs WHERE id=?", job)
        require(r["contact"] == person, "This job belongs to another contact")
        return job


def prepare(c, s, p, when, person, *, taxable=None):
    prior = period(s, when)
    detail = {"job": validate_job(c, p, person)}
    rate = decimal(p.get("taxRate") or 0, 4)
    require(rate <= 100, "Tax cannot exceed 100%")
    if rate:
        require(
            p["kind"] in ("Sale", "Invoice", "Bill", "Expense"),
            "Tax requires a sale or purchase",
        )
        # Explicit cent-rounded tax lines avoid the native percentage engine's fractional cents.
        sale = p["kind"] in ("Sale", "Invoice")
        base = taxable if taxable is not None else sum(o.money(i["amount"]) for i in p["items"])
        tax = rounded(base * rate / 100)
        if tax:
            tax_id = ensure_account(
                c,
                s,
                "Sales tax payable" if sale else "Recoverable purchase tax",
                "CURRENT_LIABILITY" if sale else "CURRENT_ASSET",
            )
            detail.update(tax=tax, taxRate=str(rate), taxAccount=tax_id)
    if prior or rate:
        detail["journal"] = True
    return detail


def journal_lines(p, detail, accounts, main, permitted):
    kind = p["kind"]
    payment = kind in o.TARGET
    items = [{"account": p["bank"], "amount": p["amount"]}] if payment else p["items"]
    require(0 < len(items) <= 100, "Provide 1 to 100 items")
    sign = 1 if kind in ("Bill", "Expense", "Receipt") else -1
    cents = Counter()
    for line in items:
        acc = local_id(line["account"])
        require(acc in accounts and accounts[acc]["role"] in permitted, "Invalid account for this entry")
        cents[acc] += sign * o.money(line["amount"])
    if detail.get("tax"):
        cents[detail["taxAccount"]] += sign * detail["tax"]
    cents[main] = -sum(cents.values())
    if detail.get("fxDocument"):
        bank = local_id(p["bank"])
        cents[bank] = sign * detail["fxCash"]
        if detail["fxGain"]:
            cents[detail["fxAccount"]] = -detail["fxGain"]
    return split(cents)


def split(amounts):
    return [
        {"account": i, "debit" if v > 0 else "credit": dollars(abs(v))}
        for i, v in amounts.items()
        if v
    ]


def journal(c, s, day, desc, amounts, meta=None, ref=""):
    return o.post(
        c,
        s,
        {
            "kind": "Journal",
            "day": day,
            "description": desc,
            "ref": ref,
            "lines": split(amounts),
        },
        internal=meta or {},
    )


def decorate(c, acts):
    if not enabled(c):
        return
    for row in o.data(c, "SELECT * FROM corrections"):
        a, b = acts[row["original"]], acts[row["offset_id"]]
        a.update(
            correction=row["mode"], offset=b["id"], reason=row["reason"], balance=0
        )
        b.update(original=a["id"], reason=row["reason"])
        if row["mode"] == "Void":
            a["voided"] = b["voided"] = True
    if o.data(c, "SELECT 1 FROM sqlite_master WHERE type='table' AND name='bank_descriptions'"):
        for row in o.data(c, """SELECT bank,activity,description FROM bank_imports
                                 JOIN bank_descriptions USING(bank,fingerprint)"""):
            acts[row["activity"]].setdefault("bankDescriptions", {})[str(row["bank"])] = row["description"]
    for row in o.data(c, "SELECT * FROM account_flags"):
        acts[row["activity"]].setdefault("marked", []).append(row["bank"])


def correct(c, s, p):
    by_id = {a["id"]: a for a in o.register(c)}
    key = local_id(p.get("id"))
    require(key in by_id, "Choose an existing transaction")
    a = by_id[key]
    mode = p["mode"]
    require(mode in ("Void", "Reverse"), "Invalid correction")
    blocked = o.correction_block(a)
    require(not blocked, blocked)
    reason = o.text(p["reason"], 250)
    day = a["day"] if mode == "Void" else o.day(p["day"])
    require(day >= a["day"], "A reversal cannot precede its original")
    require(
        mode == "Void" or all(link["day"] <= day for link in a["links"]),
        "Reversal date precedes a payment allocation",
    )
    amounts = Counter()
    for l in a["lines"]:
        amounts[l["account"]] -= l["value"]
    offset = journal(
        c,
        s,
        day,
        f"{mode} {a['num']} · {reason}",
        amounts,
        {"job": a["detail"].get("job"), "managed": "correction", "custom": a["detail"].get("custom", {})},
    )
    if s is not None and a["kind"] in o.TARGET:
        for link in s.query(o.Assignment).filter_by(transaction_id=a["txn"]).all():
            s.delete(link)
        s.commit()
    c.exec_driver_sql(
        "INSERT INTO corrections VALUES(?,?,?,?)", (a["id"], offset, mode, reason)
    )
    from migration_tools import fulfillment
    fulfillment.reopen(c, a["id"])
    c.exec_driver_sql("DELETE FROM account_flags WHERE activity=?", (a["id"],))
    # Correct the posting, not the statement. Keeping its fingerprint also
    # preserves the original bank description and prevents a later duplicate.
    return offset


def reopen(c, p):
    r = o.one(c, "SELECT * FROM statements WHERE id=?", p["id"])
    require(
        not o.data(
            c,
            "SELECT 1 FROM statements WHERE account=? AND day>?",
            r["account"],
            r["day"],
        ),
        "Reopen the latest statement first",
    )
    r["items"] = o.data(c, "SELECT * FROM cleared WHERE statement=?", r["id"])
    c.exec_driver_sql(
        "INSERT INTO statement_history(reason,record) VALUES(?,?)",
        (o.text(p["reason"]), json.dumps(r)),
    )
    c.exec_driver_sql("DELETE FROM cleared WHERE statement=?", (r["id"],))
    c.exec_driver_sql("DELETE FROM statements WHERE id=?", (r["id"],))
    return r["id"]


def bank_value(a, bank):
    return sum(l["value"] for l in a["lines"] if l["account"] == bank)


def dispatch(c, s, p):
    op = p["op"]
    if op == "settle":
        return settle(c, s, p)
    if op == "correct":
        return correct(c, s, p)
    if op == "reopen":
        return reopen(c, p)
    if op == "mark":
        bank = local_id(p["bank"])
        a = {a["id"]: a for a in o.register(c)}[local_id(p["id"])]
        require(
            o.chart(c)[bank]["role"] == "BANK"
            and bank_value(a, bank)
            and not a.get("voided")
            and bank not in a["cleared"],
            "Select an unreconciled bank entry",
        )
        require(a["day"] <= date.today().isoformat(), "Future bank entries cannot be cleared")
        if bank in a.get("marked", []):
            c.exec_driver_sql(
                "DELETE FROM account_flags WHERE bank=? AND activity=?", (bank, a["id"])
            )
        else:
            c.exec_driver_sql("INSERT INTO account_flags VALUES(?,?)", (bank, a["id"]))
        return a["id"]
    if op == "job":
        return c.exec_driver_sql(
            "INSERT INTO jobs(contact,name) VALUES(?,?)",
            (local_id(p["contact"]), o.text(p["name"])),
        ).lastrowid
    if op == "budget":
        month = date.fromisoformat(p["month"] + "-01")
        require(p["month"] == month.isoformat()[:7], "Choose a calendar month")
        accounts = o.chart(c)
        for i, v in p["amounts"].items():
            require(
                o.book.ROOTS[accounts[int(i)]["role"]] in ("Expenses", "Income"),
                "Use income or expense accounts",
            )
            n = o.money(v or "0", False)
            require(n >= 0, "Budget must be nonnegative")
            for m in range(
                month.month, 13 if p.get("throughYear") else month.month + 1
            ):
                c.exec_driver_sql(
                    "INSERT OR REPLACE INTO budgets VALUES(?,?,?)",
                    (f"{month.year}-{m:02}", int(i), n),
                )
        return p["month"]
    if op == "schedule":
        r = o.one(c, "SELECT * FROM schedules WHERE id=?", p["id"])
        if "custom" in p:
            payload = json.loads(r["payload"])
            payload["custom"] = p["custom"]
            o.cf.values(c, payload)
            c.exec_driver_sql("UPDATE schedules SET payload=? WHERE id=?", (json.dumps(payload), r["id"]))
        freq = p.get("frequency", r["frequency"])
        require(freq in o.PERIODS, "Invalid recurrence")
        d = date.fromisoformat(p["day"])
        o.check_occurrence(r, d)
        require(
            d > date.fromisoformat(r["anchor"]),
            "Select a date after the initial posting",
        )
        c.exec_driver_sql(
            "UPDATE schedules SET frequency=?, next_day=?,anchor=? WHERE id=?",
            (
                freq,
                d.isoformat(),
                d.isoformat() if p.get("resetAnchor") else r["anchor"],
                r["id"],
            ),
        )
        return r["id"]
    if op == "import":
        import bankfiles

        return bankfiles.commit(c, s, p)
    if op in ("trade", "quote"):
        return investment(c, s, p)
    if op in ("loan", "instalment"):
        return loan(c, s, p)
    raise ValueError("Unknown action")


def extras(c):
    result = {"jobs": [], "budgets": [], "loans": [], "holdings": [], "trades": []}
    if not enabled(c):
        return result
    for table in result:
        result[table] = o.data(c, "SELECT * FROM " + table)
    for h in result["holdings"]:
        trades = [t for t in result["trades"] if t["holding"] == h["id"]]
        for k in ("qty", "cost", "gain"):
            h[k] = sum(t[k] for t in trades)
        h["value"] = rounded(Decimal(h["price"]) * h["qty"] / 10000)
    for a in result["loans"]:
        a["terms"] = json.loads(a["terms"])
        a["paid"] = o.one(
            c, "SELECT count(*) n FROM instalments WHERE loan=?", a["id"]
        )["n"]
    return result


def investment(c, s, p):
    day = o.day(p["day"])
    require(
        day <= date.today().isoformat(), "Quotes and trades cannot be in the future"
    )
    price = decimal(p["price"])
    require(price > 0, "Price must be positive")
    if p["op"] == "quote":
        h = o.one(c, "SELECT * FROM holdings WHERE id=?", p["id"])
        require(day >= h["quoted"], "Use a current quote date")
        c.exec_driver_sql(
            "UPDATE holdings SET price=?,quoted=? WHERE id=?",
            (str(price), day, p["id"]),
        )
        return p["id"]
    bank = local_id(p["bank"])
    require(o.chart(c)[bank]["role"] == "BANK", "Choose a bank account")
    kind = p["kind"]
    symbol = o.text(p["symbol"], 20).upper()
    require(
        kind in ("Currency", "Security") and re.fullmatch(r"[A-Z0-9.\-]{1,20}", symbol),
        "Invalid symbol",
    )
    if kind == "Currency":
        require(
            re.fullmatch("[A-Z]{3}", symbol) and symbol != "USD",
            "Use a three-letter foreign currency code",
        )
    qty = int(decimal(p["units"]) * 1_000_000)
    amount = rounded(price * qty / 10000)
    require(
        qty > 0 and 0 < amount < 100_000_000_000, "Trade value outside supported range"
    )
    existing = o.data(
        c, "SELECT * FROM holdings WHERE kind=? AND symbol=?", kind, symbol
    )
    if not existing:
        acc = o.account(
            c,
            s,
            {
                "name": f"{kind} · {symbol}",
                "role": "CURRENT_ASSET" if kind == "Currency" else "NON_CURRENT_ASSET",
            },
        )
        i = c.exec_driver_sql(
            "INSERT INTO holdings(kind,symbol,account,price,quoted) VALUES(?,?,?,?,?)",
            (kind, symbol, acc, str(price), day),
        ).lastrowid
    else:
        h = existing[0]
        i, acc = h["id"], h["account"]
        if day >= h["quoted"]:
            c.exec_driver_sql(
                "UPDATE holdings SET price=?,quoted=? WHERE id=?", (str(price), day, i)
            )
    prior = o.one(
        c,
        "SELECT coalesce(sum(qty),0) qty,coalesce(sum(cost),0) cost,max(day) last FROM trades WHERE holding=?",
        i,
    )
    require(
        not prior["last"] or day >= prior["last"], "Post trades in chronological order"
    )
    gain = 0
    side = p["side"]
    require(side in ("Buy", "Sell"), "Invalid trade direction")
    if side == "Sell":
        require(qty <= prior["qty"], "Insufficient units")
        cost = -rounded(Decimal(prior["cost"]) * qty / prior["qty"])
        gain = amount + cost
        qty = -qty
        lines = {bank: amount, acc: cost}
        if gain:
            role = "NON_OPERATING_REVENUE" if gain > 0 else "OTHER_EXPENSE"
            gl = ensure_account(
                c, s, kind + (" gains" if gain > 0 else " losses"), role
            )
            lines[gl] = -gain
    else:
        cost = amount
        lines = {bank: -amount, acc: amount}
    activity = journal(
        c,
        s,
        day,
        f"{side} {p['units']} {symbol} at USD {price}",
        lines,
        {"managed": "trade", "symbol": symbol, "assetKind": kind},
    )
    c.exec_driver_sql(
        "INSERT INTO trades(holding,activity,qty,cost,gain,day) VALUES(?,?,?,?,?,?)",
        (i, activity, qty, cost, gain, day),
    )
    return activity


def amortize(p):
    start = date.fromisoformat(o.day(p["day"]))
    first = date.fromisoformat(o.day(p["first"]))
    principal = o.money(p["principal"])
    months = int(p["months"])
    rate = decimal(p["rate"], 4) / 1200
    require(
        1 <= months <= 600 and first > start and 0 <= rate <= Decimal("0.1"),
        "Check the term, first due date and annual rate",
    )
    payment = rounded(
        Decimal(principal) * rate / (1 - (1 + rate) ** (-months))
        if rate
        else Decimal(principal) / months
    )
    result = []
    due = first
    for n in range(1, months + 1):
        interest = rounded(rate * principal)
        part = principal if n == months else payment - interest
        require(
            0 < part <= principal and (part < principal or n == months),
            "Term is too long for this principal",
        )
        principal -= part
        result.append(
            {
                "n": n,
                "day": due.isoformat(),
                "principal": part,
                "interest": interest,
                "total": interest + part,
                "balance": principal,
            }
        )
        due = o.shift(due, "Monthly", first.day)
    return result


def loan(c, s, p):
    if p["op"] == "loan":
        terms = amortize(p)
        bank = local_id(p["bank"])
        require(o.chart(c)[bank]["role"] == "BANK", "Choose a bank account")
        name = o.text(p["name"], 120)
        account = o.account(
            c, s, {"name": "Loan · " + name, "role": "NON_CURRENT_LIABILITY"}
        )
        interest = ensure_account(c, s, "Loan interest", "OPERATING_EXPENSE")
        amount = o.money(p["principal"])
        funding = journal(
            c,
            s,
            p["day"],
            "Loan proceeds · " + name,
            {bank: amount, account: -amount},
            {"managed": "loan"},
        )
        return c.exec_driver_sql(
            "INSERT INTO loans(name,account,bank,interest,terms,funding) VALUES(?,?,?,?,?,?)",
            (name, account, bank, interest, json.dumps(terms), funding),
        ).lastrowid
    a = o.one(c, "SELECT * FROM loans WHERE id=?", p["id"])
    paid = o.one(c, "SELECT count(*) n FROM instalments WHERE loan=?", a["id"])["n"]
    terms = json.loads(a["terms"])
    require(paid < len(terms) and p["n"] == paid + 1, "Payment is not next in sequence")
    t = terms[paid]
    activity = journal(
        c,
        s,
        t["day"],
        f"{a['name']} · payment {t['n']}",
        {
            a["bank"]: -t["total"],
            a["account"]: t["principal"],
            a["interest"]: t["interest"],
        },
        {"managed": "loan"},
    )
    c.exec_driver_sql(
        "INSERT INTO instalments VALUES(?,?,?)", (a["id"], t["n"], activity)
    )
    return activity


def foreign_document(p):
    """Translate a two-decimal foreign document at the user-supplied USD rate."""
    currency = o.text(p["currency"], 3).upper()
    require(
        re.fullmatch("[A-Z]{3}", currency)
        and currency != "USD"
        and p["kind"] in ("Invoice", "Bill"),
        "A foreign currency code is required for an invoice or bill",
    )
    require(
        not p.get("frequency") and not decimal(p.get("taxRate") or 0, 4),
        "Use a non-recurring, tax-exclusive foreign document",
    )
    rate = decimal(p["rate"])
    require(rate > 0, "Enter USD per foreign unit")
    items = []
    foreign = 0
    for line in p["items"]:
        n = o.money(line["amount"])
        foreign += n
        translated = rounded(n * rate)
        require(translated > 0, "Line is below one USD cent")
        items.append(dict(line, foreignAmount=dollars(n), amount=dollars(translated)))
    return dict(p, items=items), {
        "currency": currency,
        "foreignTotal": foreign,
        "rate": str(rate),
        "journal": True,
    }


def settle(c, s, p):
    doc = {a["id"]: a for a in o.register(c)}[local_id(p["id"])]
    detail = doc["detail"]
    n = o.money(p["units"])
    rate = decimal(p["rate"])
    require(
        doc["kind"] in ("Invoice", "Bill")
        and detail.get("currency")
        and 0 < n <= doc["foreignRemaining"],
        "Check the currency and outstanding amount",
    )
    applied = rounded(Decimal(doc["balance"]) * n / doc["foreignRemaining"])
    require(
        applied and (n == doc["foreignRemaining"] or applied < doc["balance"]),
        "This partial settlement cannot be represented in USD cents",
    )
    paid = rounded(n * rate)
    require(0 < paid < 100_000_000_000, "Invalid settlement amount")
    receipt = doc["kind"] == "Invoice"
    gain = (paid - applied) * (1 if receipt else -1)
    gl = (
        ensure_account(
            c,
            s,
            "Exchange gains" if gain > 0 else "Exchange losses",
            "NON_OPERATING_REVENUE" if gain > 0 else "OTHER_EXPENSE",
        )
        if gain
        else None
    )
    info = {
        "fxDocument": doc["id"],
        "foreignPaid": n,
        "rate": str(rate),
        "currency": detail["currency"],
        "bookAmount": applied,
        "fxCash": paid,
        "fxGain": gain,
        "fxAccount": gl,
        "journal": True,
    }
    return o.post(
        c,
        s,
        {
            "day": p["day"],
            "kind": "Receipt" if receipt else "Payment",
            "bank": local_id(p["bank"]),
            "contact": doc["contact"],
            "description": f"Settle {doc['num']} · {dollars(n)} {detail['currency']}",
            "amount": dollars(applied),
            "custom": p.get("custom", {}),
            "allocations": [{"id": doc["id"], "amount": dollars(applied)}],
        },
        internal=info,
    )


def validate_balances(c, acts, accounts, totals):
    if not enabled(c):
        return
    state = extras(c)
    for h in state["holdings"]:
        require(
            totals[accounts[h["account"]]["name"]] == h["cost"] and h["qty"] >= 0,
            "Holding differs from ledger cost",
        )
    for loan in state["loans"]:
        due = sum(t["principal"] for t in loan["terms"][loan["paid"] :])
        require(
            -totals[accounts[loan["account"]]["name"]] == due,
            "Loan differs from principal schedule",
        )
    by_id = {a["id"]: a for a in acts}
    for a in acts:
        if a.get("offset"):
            net = Counter()
            for item in a["lines"] + by_id[a["offset"]]["lines"]:
                net[item["account"]] += item["value"]
            require(not any(net.values()), "Correction does not offset original")
        if a["detail"].get("foreignTotal"):
            require(
                a["foreignRemaining"] >= 0
                and bool(a["foreignRemaining"]) == bool(a["balance"]),
                "Foreign balance differs from open document",
            )
