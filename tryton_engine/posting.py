"""Native accounting operations in a single Tryton server transaction per batch."""

from collections import Counter
from datetime import date
from decimal import Decimal
from trytond.transaction import Transaction, TransactionError
from psycopg import sql
from psycopg.types.json import Jsonb
from settlement import match
import balances


def ensure(value, message):
    if not value:
        raise ValueError(message)


def periods(get, company, years):
    Fiscal = get("account.fiscalyear")
    Sequence = get("ir.sequence.strict")
    (kind,) = get("ir.sequence.type").search([("name", "=", "Account Move")], limit=1)
    present = {f.start_date.year for f in Fiscal.search([])}
    for year in sorted(years - present):
        name = str(year)
        (seq,) = Sequence.create(
            [dict(name=name, sequence_type=kind.id, company=company.id)]
        )
        (fiscal,) = Fiscal.create(
            [
                dict(
                    name=name,
                    start_date=date(year, 1, 1),
                    end_date=date(year, 12, 31),
                    company=company.id,
                    move_sequence=seq.id,
                )
            ]
        )
        Fiscal.create_period([fiscal])
    return {
        (period.start_date.year, period.start_date.month): period.id
        for period in get("account.period").search([("type", "=", "standard")])
    }


def account_type(role):
    income = role.endswith("_REVENUE")
    cost = role.endswith("_EXPENSE")
    asset = role in (
        "BANK",
        "CURRENT_ASSET",
        "NON_CURRENT_ASSET",
        "CONTRA_ASSET",
        "INVENTORY",
        "RECEIVABLE",
    )
    return dict(
        name=role.replace("_", " ").title(),
        statement="income" if income or cost else "balance",
        assets=asset,
        receivable=role == "RECEIVABLE",
        payable=role == "PAYABLE",
        stock=role == "INVENTORY",
        revenue=income,
        expense=cost,
    )


def directory(get, company, data, cur):
    Party = get("party.party")
    Account = get("account.account")
    Type = get("account.account.type")
    if company.party.name != data["company"]:
        Party.write([company.party], {"name": data["company"]})
    types = {t.name: t for t in Type.search([])}
    required = [
        account_type(key) for key in sorted({a["role"] for a in data["accounts"]})
    ]
    missing = [dict(t, company=company.id) for t in required if t["name"] not in types]
    if missing:
        types.update({t.name: t for t in Type.create(missing)})
    by_code = {a.code: a for a in Account.search([])}
    accounts = {}
    new = []
    for row in data["accounts"]:
        role = row["role"]
        code = str(row["code"])
        kind = types[account_type(role)["name"]]
        if code in by_code:
            acc = by_code[code]
            ensure(acc.type.id == kind.id, "Account type changed")
            if acc.name != row["name"]:
                Account.write([acc], dict(name=row["name"]))
        else:
            new.append(
                dict(
                    code=code,
                    name=row["name"],
                    type=kind.id,
                    company=company.id,
                    reconcile=role in ("RECEIVABLE", "PAYABLE"),
                    party_required=role in ("RECEIVABLE", "PAYABLE"),
                )
            )
    if new:
        by_code.update({a.code: a for a in Account.create(new)})
    accounts = {a["id"]: by_code[str(a["code"])].id for a in data["accounts"]}
    cur.execute("SELECT local_id,party FROM la_party")
    parties = dict(cur.fetchall())
    to_create = []
    for p in data["parties"]:
        if p["id"] not in parties:
            to_create.append(p)
        elif Party(parties[p["id"]]).name != p["name"]:
            Party.write([Party(parties[p["id"]])], {"name": p["name"]})
    if to_create:
        for row, party in zip(
            to_create,
            Party.create([dict(name=p["name"]) for p in to_create]),
            strict=True,
        ):
            parties[row["id"]] = party.id
            cur.execute("INSERT INTO la_party VALUES(%s,%s)", (row["id"], party.id))
    return accounts, parties


def post(get, company, data, cur, accounts, parties):
    Move = get("account.move")
    (journal,) = get("account.journal").search([("code", "=", "MISC")], limit=1)
    controls = {
        a["id"] for a in data["accounts"] if a["role"] in ("RECEIVABLE", "PAYABLE")
    }
    cur.execute("SELECT local_id,move FROM la_move")
    existing = dict(cur.fetchall())
    pending = [x for x in data["entries"] if x["id"] not in existing]
    if not pending:
        return
    period = periods(get, company, {int(x["day"][:4]) for x in pending})
    values = []
    for row in pending:
        day = date.fromisoformat(row["day"])
        lines = []
        for aid, signed in row["lines"]:
            value = Decimal(signed).scaleb(-2)
            item = dict(
                account=accounts[aid],
                debit=max(value, Decimal(0)),
                credit=max(-value, Decimal(0)),
            )
            if aid in controls:
                item["party"] = parties[row["party"]]
                if row.get("due"):
                    item["maturity_date"] = date.fromisoformat(row["due"])
            lines.append(item)
        values.append(
            dict(
                company=company.id,
                journal=journal.id,
                period=period[day.year, day.month],
                date=day,
                description=row["number"] + " " + (row["ref"] or ""),
                lines=[("create", lines)],
            )
        )
    moves = Move.create(values)
    Move.post(moves)
    cur.executemany(
        "INSERT INTO la_move VALUES(%s,%s,%s)",
        [
            (row["id"], move.id, row["number"])
            for row, move in zip(pending, moves, strict=True)
        ],
    )


def verify(cur, data):
    cur.execute("""SELECT x.local_id,x.number,m.date,m.state,a.code,l.debit,l.credit,p.local_id,l.maturity_date,m.number,m.id,l.id,l.reconciliation
    FROM account_move m LEFT JOIN la_move x ON m.id=x.move
    JOIN account_move_line l ON m.id=l.move JOIN account_account a ON a.id=l.account
    LEFT JOIN la_party p ON p.party=l.party ORDER BY l.id""")
    cur2 = Transaction().connection.cursor()
    cur2.execute("SELECT code,name FROM account_account")
    ensure(
        dict(cur2.fetchall()) == {str(a["code"]): a["name"] for a in data["accounts"]},
        "Chart mismatch",
    )
    cur2.execute(
        "SELECT x.local_id,p.name FROM la_party x JOIN party_party p ON x.party=p.id"
    )
    ensure(
        dict(cur2.fetchall()) == {p["id"]: p["name"] for p in data["parties"]},
        "Party mismatch",
    )
    actual = Counter()
    ids = {}
    controls = {
        a["id"] for a in data["accounts"] if a["role"] in ("RECEIVABLE", "PAYABLE")
    }
    codes = {str(a["code"]): a["id"] for a in data["accounts"]}
    expected = Counter()
    for r in data["entries"]:
        for aid, v in r["lines"]:
            ensure(isinstance(v, int) and v != 0, "Expected integer cents")
            party, due = (r["party"], r["due"]) if aid in controls else (None, None)
            expected[r["id"], r["number"], r["day"], aid, v, party, due] += 1
    for (
        key,
        num,
        day,
        state,
        code,
        dr,
        cr,
        party,
        due,
        post_number,
        mid,
        _lid,
        _match,
    ) in cur.fetchall():
        ensure(
            state == "posted"
            and post_number
            and key is not None
            and (dr > 0) != (cr > 0),
            "Incomplete Tryton posting",
        )
        value = (dr - cr) * 100
        ensure(value == int(value), "Sub-cent posting")
        actual[
            key,
            num,
            str(day),
            codes[code],
            int(value),
            party,
            str(due) if due else None,
        ] += 1
        ids[key] = [mid, post_number]
    ensure(
        expected == actual and len(ids) == len(data["entries"]),
        "Journal differs from Tryton",
    )
    return ids


def process(cfg, database, data):
    get = cfg.pool.get
    preview = data["action"] == "preview"
    audit = data["action"] == "audit"
    extras = {}
    for _ in range(12):
        try:
            with Transaction().start(
                database, cfg.user, context=cfg.context, readonly=audit, **extras
            ) as tx:
                cur = tx.connection.cursor()
                (company,) = get("company.company").search([])
                ensure(company.currency.code == "USD", "Expected USD company")
                with tx.set_context(company=company.id):
                    if not audit and not data.get("previous"):
                        cur.execute(
                            "CREATE TABLE la_book (tid text PRIMARY KEY,allocations jsonb NOT NULL)"
                        )
                        cur.execute(
                            "CREATE TABLE la_move (local_id bigint PRIMARY KEY,move bigint UNIQUE REFERENCES account_move(id),number text UNIQUE)"
                        )
                        cur.execute(
                            "CREATE TABLE la_party (local_id bigint PRIMARY KEY,party bigint UNIQUE REFERENCES party_party(id))"
                        )
                    cur.execute("SELECT tid FROM la_book")
                    ensure(
                        cur.fetchall()
                        == ([(data["previous"],)] if data.get("previous") else []),
                        "Workspace is out of sync",
                    )
                    if audit:
                        cur.execute("SELECT allocations FROM la_book")
                        ensure(
                            cur.fetchone()[0] == data["links"],
                            "Payment allocation mismatch",
                        )
                    if not audit:
                        accounts, parties = directory(get, company, data, cur)
                        post(get, company, data, cur, accounts, parties)
                    match(get, cur, data, audit)
                    result = verify(cur, data)
                    if audit or preview:
                        report = balances.check(get, data)
                        cur.execute("SELECT count(*) FROM account_move_reconciliation")
                        report["reconciliations"] = cur.fetchone()[0]
                        if audit:
                            return dict(ids=result, proof=report)
                    if not preview:
                        if data.get("previous"):
                            cur.execute(
                                "UPDATE la_book SET tid=%s,allocations=%s",
                                (data["tid"], Jsonb(data["links"])),
                            )
                        else:
                            cur.execute(
                                "INSERT INTO la_book VALUES(%s,%s)",
                                (data["tid"], Jsonb(data["links"])),
                            )
                        cur.execute(
                            sql.SQL("PREPARE TRANSACTION {}").format(
                                sql.Literal(data["tid"])
                            )
                        )
                    tx.rollback()
                    return result
        except TransactionError as error:
            error.fix(extras)
    raise RuntimeError("Tryton retry limit reached")
