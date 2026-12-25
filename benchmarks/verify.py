"""Independently reopen the three artifacts, including labels, using no ORM or pickle."""

import hashlib
import json
import sqlite3
import sys

from collections import Counter
from decimal import Decimal
from pathlib import Path

from beancount import loader
from beancount.core.data import Transaction

prefix = sys.argv[1] if len(sys.argv) > 1 else "full"
base = Path(__file__).resolve().parent
queries = {
    "python-accounting": """SELECT t.transaction_no, substr(l.transaction_date,1,10), a.name,
         l.amount, lower(l.entry_type), t.narration FROM ledger l
         JOIN "transaction" t ON t.id=l.transaction_id JOIN account a ON a.id=l.post_account_id""",
    "django-ledger": """SELECT j.description, substr(j.timestamp,1,10), a.name, t.amount,
         t.tx_type, t.description FROM django_ledger_transactionmodel t
         JOIN django_ledger_journalentrymodel j ON t.journal_entry_id=j.uuid
         JOIN django_ledger_accountmodel a ON t.account_id=a.uuid WHERE j.posted=1""",
}


def rows(name, path):
    if name == "beancount":
        loader.initialize(use_cache=False)
        entries, errors, _ = loader.load_file(str(path / "book.bean"))
        assert not errors, errors[:1]
        for entry in entries:
            if isinstance(entry, Transaction):
                for p in entry.postings:
                    assert p.units.currency == "USD"
                    yield (
                        entry.narration,
                        str(entry.date),
                        p.account,
                        p.units.number,
                        entry.payee,
                    )
    else:
        with sqlite3.connect(
            (path / "data.sqlite").as_uri() + "?mode=ro", uri=True
        ) as con:
            assert con.execute("PRAGMA integrity_check").fetchall() == [("ok",)]
            assert not con.execute("PRAGMA foreign_key_check").fetchall()
            for key, day, account, amount, side, label in con.execute(queries[name]):
                assert side in ("debit", "credit")
                yield (
                    key,
                    day,
                    account,
                    Decimal(str(amount)) * (1 if side == "debit" else -1),
                    label,
                )


def main():
    reports = {}
    inputs = set()
    for name in ["beancount", *queries]:
        run = prefix + "-" + name
        record = json.loads((base / "results" / f"{run}.json").read_text())
        inputs.add(record["fixture"])
        values = []
        raw = []
        aliases = 0
        sums = Counter()
        counts = Counter()
        months = set()
        total = Counter()
        for key, date, account, amount, label in rows(name, base / "work" / run):
            cents = int(amount * 100)
            assert cents == amount * 100
            raw.append(f"{key}|{date}|{account}|{cents}|{label}\n")
            # Keep the byte-exact comparison. Test separately whether this one
            # known upstream change is sufficient to explain the difference.
            if name == "python-accounting" and account == "Liabilities:Salestax":
                account = "Liabilities:SalesTax"
                aliases += 1
            values.append(f"{key}|{date}|{account}|{cents}|{label}\n")
            counts[key] += 1
            sums[key] += cents
            months.add(date[:7])
            total[account] += cents
        assert (
            len(counts) == 100000
            and set(counts.values()) == {2}
            and not any(sums.values())
        )
        assert (
            len(months) == 60
            and len(total) == 6
            and record["matched"] == len(values) == 200000
        )
        digest = hashlib.sha256("".join(sorted(values)).encode()).hexdigest()
        reports[name] = dict(
            journals=len(counts),
            postings=len(values),
            months=len(months),
            signed_cents=dict(total),
            raw_sha256=hashlib.sha256("".join(sorted(raw)).encode()).hexdigest(),
            tax_account_case_changes=aliases,
            mapped_sha256=digest,
        )
        print(name, digest, aliases, flush=True)
    assert len(inputs) == 1 and len({x["mapped_sha256"] for x in reports.values()}) == 1
    (
        base
        / "results"
        / ("verification.json" if prefix == "full" else prefix + "-verification.json")
    ).write_text(json.dumps(reports, indent=2) + "\n")


if __name__ == "__main__":
    main()
