"""Build one derived Python Accounting book from a verified OwnBook snapshot."""

import argparse
import json
import os
import sqlite3
import sys
import tempfile
from collections import Counter, defaultdict
from contextlib import closing
from datetime import date, datetime, timedelta
from decimal import Decimal
from pathlib import Path

import relationships
from archive import ROOT, read
from migration import cents, require
from setup_book import check_sources


# The source checkout includes configuration outside its package. Load it in place.
def accounting():
    from types import SimpleNamespace

    bytecode = sys.dont_write_bytecode
    sys.dont_write_bytecode = True
    sys.path.insert(0, str(ROOT / "upstream/python-accounting"))
    try:
        from python_accounting.database.session import get_session
        from python_accounting.models import (
            Account,
            Base,
            Currency,
            Entity,
            LineItem,
            ReportingPeriod,
        )
        from python_accounting.transactions import JournalEntry

        return SimpleNamespace(
            get_session=get_session,
            Account=Account,
            Base=Base,
            Currency=Currency,
            Entity=Entity,
            LineItem=LineItem,
            ReportingPeriod=ReportingPeriod,
            JournalEntry=JournalEntry,
        )
    finally:
        sys.path.pop(0)
        sys.dont_write_bytecode = bytecode


# Use generated names in the parser. No imported text can become a directive.
ROOTS = {
    **dict.fromkeys(
        [
            "BANK",
            "CURRENT_ASSET",
            "NON_CURRENT_ASSET",
            "CONTRA_ASSET",
            "INVENTORY",
            "RECEIVABLE",
        ],
        "Assets",
    ),
    **dict.fromkeys(
        ["PAYABLE", "CURRENT_LIABILITY", "NON_CURRENT_LIABILITY"], "Liabilities"
    ),
    **dict.fromkeys(["OPERATING_REVENUE", "NON_OPERATING_REVENUE"], "Income"),
    **dict.fromkeys(
        ["OPERATING_EXPENSE", "DIRECT_EXPENSE", "OVERHEAD_EXPENSE", "OTHER_EXPENSE"],
        "Expenses",
    ),
    "EQUITY": "Equity",
}


def audit(controls, roles, posted):
    """Recompute book movements in memory with Beancount, starting from zero."""
    from beancount import loader
    from beancount.core.data import Balance, Transaction

    names = {
        name: f"{ROOTS[role]}:A{i}"
        for i, (name, role) in enumerate(sorted(roles.items()))
    }
    start = date.fromisoformat(controls["from"])
    end = date.fromisoformat(controls["through"]) + timedelta(days=1)
    lines = [f"{start} open {alias} USD" for alias in names.values()]
    for i, ((_, day), entries) in enumerate(posted.items()):
        lines.append(f'{day} * "J{i}"')
        for account, amount in entries:
            lines.append(f"  {names[account]}  {Decimal(amount).scaleb(-2):.2f} USD")
    for account, alias in names.items():
        amount = Decimal(cents(controls["movement"][account])).scaleb(-2)
        lines.append(f"{end} balance {alias} {amount:.2f} ~ 0 USD")
    entries, errors, _ = loader.load_string("\n".join(lines) + "\n")
    require(not errors, f"Beancount validation failed {errors[:2]}")
    require(
        sum(isinstance(e, Transaction) for e in entries) == controls["transactions"]
        and sum(isinstance(e, Balance) for e in entries) == len(names),
        "Beancount verification incomplete",
    )


def post(pa, session, entity, accounts, group):
    # A simple entry can have several contra lines. For many-to-many use
    # the engine's compound mode. The main account may not recur as a line.
    frequencies = Counter(row[7] for row in group)
    single = [row for row in group if frequencies[row[7]] == 1]
    require(single, f"No distinct main account for {group[0][1]}")
    sides = Counter(bool(row[8]) for row in group)
    main = next((r for r in single if sides[bool(r[8])] == 1), single[0])
    _, key, day, kind, ref, _, _, name, dr, cr = main
    compound = any(bool(r[8]) == bool(dr) for r in group if r is not main)
    journal = pa.JournalEntry(
        entity_id=entity,
        transaction_no=key,
        transaction_date=datetime.fromisoformat(day).replace(hour=12),
        narration=kind,
        reference=ref,
        account_id=accounts[name],
        credited=bool(cr),
        compound=compound,
        main_account_amount=Decimal(dr + cr).scaleb(-2) if compound else Decimal(0),
    )
    items = [
        pa.LineItem(
            entity_id=entity,
            account_id=accounts[r[7]],
            quantity=1,
            amount=Decimal(r[8] + r[9]).scaleb(-2),
            credited=bool(r[9]),
            narration=r[6] or kind,
        )
        for r in group
        if r is not main
    ]
    session.add_all(items)
    session.flush()
    journal.line_items.update(items)
    session.add(journal)
    session.flush()
    journal.post(session)


def write_book(path, key, controls, roles, groups):
    from sqlalchemy import URL, create_engine

    pa = accounting()
    engine = create_engine(URL.create("sqlite", database=str(path)))
    try:
        pa.Base.metadata.create_all(engine)
        # Own the outer transaction since the engine commits its session internally.
        with engine.begin() as conn, pa.get_session(conn) as session:
            session.expire_on_commit = False
            entity = pa.Entity(name=controls["company"])
            session.add(entity)
            session.commit()
            currency = pa.Currency(name="US Dollar", code="USD", entity_id=entity.id)
            session.add(currency)
            session.flush()
            entity.currency_id = currency.id
            session.commit()
            years = sorted({int(group[0][2][:4]) for group in groups.values()})
            period = pa.ReportingPeriod
            used = {r.calendar_year for r in session.query(period)}
            for index, year in enumerate(sorted(set(years) - used), start=2):
                session.add(
                    period(
                        calendar_year=year,
                        entity_id=entity.id,
                        period_count=index,
                        status=period.Status.ADJUSTING,
                    )
                )
                session.commit()
            conn.exec_driver_sql(
                "CREATE TABLE archive_snapshot (snapshot TEXT PRIMARY KEY)"
            )
            conn.exec_driver_sql("INSERT INTO archive_snapshot VALUES (?)", (key,))
            conn.exec_driver_sql(
                "CREATE TABLE archive_accounts (account_id INTEGER PRIMARY KEY REFERENCES account(id), original_name TEXT UNIQUE NOT NULL)"
            )
            if "documents" in controls:
                relationships.save(conn, controls)
            ids = {}
            for name, role in sorted(roles.items()):
                account = pa.Account(
                    entity_id=entity.id,
                    currency_id=currency.id,
                    name=name,
                    account_type=pa.Account.AccountType[role],
                )
                session.add(account)
                session.flush()
                ids[name] = account.id
                conn.exec_driver_sql(
                    "INSERT INTO archive_accounts VALUES (?,?)", (account.id, name)
                )
            session.commit()
            for group in groups.values():
                post(pa, session, entity.id, ids, group)
    finally:
        engine.dispose()


def readonly(path):
    return closing(sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True))


def verify_book(path, key, controls, roles, groups, with_audit):
    expected = Counter()
    for txn, group in groups.items():
        for _, _, day, _, _, _, _, account, dr, cr in group:
            expected[txn, day, account, bool(cr)] += dr + cr
    actual = Counter()
    posted = defaultdict(list)
    with readonly(path) as db:
        db.execute("BEGIN")
        require(
            db.execute("PRAGMA integrity_check").fetchall() == [("ok",)]
            and not db.execute("PRAGMA foreign_key_check").fetchall(),
            "SQLite integrity failure",
        )
        require(
            db.execute("SELECT snapshot FROM archive_snapshot").fetchall() == [(key,)],
            "Book belongs to a different snapshot",
        )
        require(
            db.execute(
                "SELECT e.name,c.code FROM entity e JOIN currency c ON c.entity_id=e.id AND c.id=e.currency_id"
            ).fetchall()
            == [(controls["company"], "USD")],
            "Company or currency mismatch",
        )
        require(
            db.execute("SELECT COUNT(*) FROM currency").fetchone() == (1,)
            and not db.execute(
                "SELECT 1 FROM recyclable WHERE deleted_at IS NOT NULL OR destroyed_at IS NOT NULL LIMIT 1"
            ).fetchone(),
            "Unexpected currency or deleted records",
        )
        if "documents" in controls:
            relationships.check_saved(db, controls)
        chart = db.execute(
            "SELECT m.original_name,a.name,a.account_type FROM account a LEFT JOIN archive_accounts m ON m.account_id=a.id"
        ).fetchall()
        require(
            Counter(chart)
            == Counter((name, name.title(), role) for name, role in roles.items()),
            "Account mapping mismatch",
        )
        headers = db.execute(
            'SELECT transaction_no,substr(transaction_date,1,10),narration,reference FROM "transaction"'
        ).fetchall()
        require(
            sorted(headers) == sorted(group[0][1:5] for group in groups.values()),
            "Journal identity mismatch",
        )
        for txn, day, name, side, value in db.execute("""
            SELECT t.transaction_no, substr(l.transaction_date,1,10), m.original_name, l.entry_type, l.amount
            FROM ledger l LEFT JOIN "transaction" t ON t.id=l.transaction_id
            LEFT JOIN archive_accounts m ON m.account_id=l.post_account_id
            ORDER BY l.transaction_id, l.id"""):
            amount = Decimal(str(value)) * 100
            require(
                side in ("DEBIT", "CREDIT") and amount > 0 and amount == int(amount),
                "Invalid ledger posting",
            )
            actual[txn, day, name, side == "CREDIT"] += int(amount)
            posted[txn, day].append(
                (name, int(amount) if side == "DEBIT" else -int(amount))
            )
    require(
        actual == expected,
        "Posted amounts differ from source by journal, day, account or side",
    )
    debits = sum(value for (_, _, _, credit), value in actual.items() if not credit)
    credits = sum(value for (_, _, _, credit), value in actual.items() if credit)
    require(debits == credits, "Trial balance mismatch")
    if with_audit:
        audit(controls, roles, posted)
    return {
        "snapshot": key,
        "journals": len(posted),
        "source_lines": controls["lines"],
        "ledger_postings": sum(map(len, posted.values())),
        "accounts": len(roles),
        "debits_usd": str(Decimal(debits).scaleb(-2)),
        "credits_usd": str(Decimal(credits).scaleb(-2)),
        "beancount_checked": with_audit,
    }


def build(db, key, roles, output, with_audit=False):
    controls, rows = read(db, key)
    if "qbo" in controls:
        require(
            roles == controls["qbo"]["roles"], "QBO account types differ from source"
        )
        with_audit = True
    if any(r[3] in relationships.TARGET for r in rows):
        require("documents" in controls, "Payment allocation evidence required")
    require(
        isinstance(roles, dict)
        and roles.keys() == controls["movement"].keys()
        and all(isinstance(v, str) and v in ROOTS for v in roles.values()),
        "Supply exactly one supported account type for every source account",
    )
    groups = defaultdict(list)
    for row in rows:
        require(
            row[8] + row[9] < 100_000_000_000,
            f"Amount outside engine precision on row {row[0]}",
        )
        groups[row[1]].append(row)
    output = Path(output)
    if output.exists():
        return verify_book(output, key, controls, roles, groups, with_audit)
    output.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=output.parent, prefix=".staging-") as folder:
        staged = Path(folder) / "ledger.sqlite"
        write_book(staged, key, controls, roles, groups)
        summary = verify_book(staged, key, controls, roles, groups, with_audit)
        os.link(staged, output)  # atomic and never replaces an existing file
        return summary


if __name__ == "__main__":
    os.umask(0o077)
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("snapshot")
    parser.add_argument("accounts", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("--database", type=Path, default=ROOT / "data/archive.sqlite")
    parser.add_argument(
        "--audit",
        action="store_true",
        help="Run the additional Beancount check in memory",
    )
    args = parser.parse_args()
    check_sources()
    try:
        with readonly(args.database) as db:
            print(
                json.dumps(
                    build(
                        db,
                        args.snapshot,
                        json.loads(args.accounts.read_text()),
                        args.output,
                        args.audit,
                    ),
                    indent=2,
                )
            )
    except (ValueError, OSError, sqlite3.Error, ImportError) as exc:
        parser.exit(1, str(exc) + "\n")
