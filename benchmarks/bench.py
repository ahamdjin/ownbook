"""A common, deterministic ledger replay. No imports from production databases."""

import hashlib
import json
import os
import resource
import sys
import time
from collections import defaultdict
from datetime import datetime, timezone
from decimal import Decimal as D
from pathlib import Path

base = Path(__file__).resolve().parent
engine = sys.argv[1]
n = int(sys.argv[2])
run = sys.argv[3]
interrupt = sys.argv[4:] == ["--interrupt"]
if Path(run).name != run or run in (".", "..", "") or not 0 < n <= 1000000 or n % 10:
    raise ValueError(
        "Use a new run name and a positive multiple of ten, up to one million."
    )
if interrupt and n != 2000:
    raise ValueError("Interruption requires a 2000-entry test book.")
(base / "results").mkdir(exist_ok=True)
if (base / "results" / f"{run}.json").exists():
    raise FileExistsError(run)
sys.dont_write_bytecode = True
path = base / "work" / run
path.mkdir(parents=True)
assert engine in ["python-accounting", "django-ledger", "beancount"] and n % 10 == 0
repo = base.parent / "upstream" / engine
if engine != "beancount":
    sys.path.insert(0, str(repo))
names = [
    "Assets:Bank",
    "Assets:Receivable",
    "Income:Services",
    "Expenses:Supplies",
    "Liabilities:Payable",
    "Liabilities:SalesTax",
]


def source_rows():
    for i in range(n // 10):
        year = 2022 + i * 5 // (n // 10)
        month = 1 + (i * 60 // (n // 10)) % 12
        date = datetime(year, month, 1 + (i % 26), 12)
        amt = 10000 + i * 37 % 260000
        tax = (amt * 8 + 50) // 100
        paid = amt // 2
        cost = 1000 + i * 53 % 42000
        for j, (dr, cr, value, what) in enumerate(
            [
                (1, 2, amt, "invoice"),
                (1, 5, tax, "tax"),
                (0, 1, paid, "receipt"),
                (3, 4, cost, "bill"),
                (4, 0, cost, "settlement"),
                (3, 0, 509, "expense"),
                (0, 2, 18015, "sale"),
                (2, 0, 315, "refund"),
                (5, 0, tax, "remittance"),
                (0, 1, amt + tax - paid - (i % 4) * 100, "receipt"),
            ]
        ):
            yield (
                f"T{i * 10 + j:06}",
                date,
                dr,
                cr,
                D(value).scaleb(-2),
                f"{what} C{i % 127:03}",
            )


def fixture():
    yield from source_rows()
    if sys.argv[4:] == ["--duplicate"]:
        yield next(source_rows())


def log(*a):
    print(*a, flush=True)


if engine == "python-accounting":
    from python_accounting.database.session import get_session
    from python_accounting.models import (
        Account,
        Base,
        Currency,
        Entity,
        Ledger,
        LineItem,
        ReportingPeriod,
    )
    from python_accounting.transactions import JournalEntry
    from sqlalchemy import create_engine, select

    db = create_engine("sqlite:///" + str(path / "data.sqlite"))
    Base.metadata.create_all(db)
    conn = db.connect()
    s = get_session(conn)
    s.expire_on_commit = False
    entity = Entity(name="Northline")
    s.add(entity)
    s.commit()
    eid = entity.id
    cur = Currency(name="USD", code="USD", entity_id=eid)
    s.add(cur)
    s.commit()
    acc = [
        Account(
            name=name,
            account_type=getattr(Account.AccountType, role),
            entity_id=eid,
            currency_id=cur.id,
        )
        for name, role in zip(
            names,
            [
                "BANK",
                "RECEIVABLE",
                "OPERATING_REVENUE",
                "OPERATING_EXPENSE",
                "PAYABLE",
                "CURRENT_LIABILITY",
            ],
        )
    ]
    s.add_all(acc)
    s.commit()
    for y in range(2022, 2027):
        if not s.query(ReportingPeriod).filter_by(calendar_year=y).first():
            s.add(
                ReportingPeriod(
                    entity_id=eid,
                    calendar_year=y,
                    period_count=y - 2019,
                    status=ReportingPeriod.Status.ADJUSTING,
                )
            )
            s.commit()
    s.commit()
    ids = [a.id for a in acc]

    def post(key, dt, dr, cr, amt, label):
        t = JournalEntry(
            narration=label,
            transaction_date=dt,
            entity_id=eid,
            account_id=ids[cr],
            credited=True,
            transaction_no=key,
        )
        line = LineItem(
            narration=label, account_id=ids[dr], amount=amt, quantity=1, entity_id=eid
        )
        s.add(line)
        s.flush()
        t.line_items.add(line)
        s.add(t)
        s.flush()
        t.post(s)

    def replay():
        with conn.begin():
            for i, r in enumerate(fixture(), 1):
                post(*r)
                if i % 1000 == 0:
                    log(i, time.monotonic() - start)
                    if interrupt:
                        os._exit(77)

    def read():
        from python_accounting.models import Transaction

        s.close()
        conn.close()
        db.dispose()
        with db.connect() as c:
            for k, dt, a, side, amount in c.execute(
                select(
                    Transaction.transaction_no,
                    Ledger.transaction_date,
                    Ledger.post_account_id,
                    Ledger.entry_type,
                    Ledger.amount,
                ).select_from(
                    Ledger.__table__.join(
                        Transaction.__table__, Ledger.transaction_id == Transaction.id
                    )
                )
            ):
                yield k, dt, ids.index(a), amount if side.name == "DEBIT" else -amount
elif engine == "django-ledger":
    from django.conf import settings

    settings.configure(
        SECRET_KEY="benchmark-only",
        DATABASES={
            "default": {
                "ENGINE": "django.db.backends.sqlite3",
                "NAME": str(path / "data.sqlite"),
            }
        },
        INSTALLED_APPS=[
            "django.contrib.auth",
            "django.contrib.contenttypes",
            "django_ledger",
        ],
        USE_TZ=True,
        TIME_ZONE="UTC",
    )
    import django

    django.setup()
    from django.contrib.auth import get_user_model
    from django.core.management import call_command
    from django.db import connection, transaction
    from django_ledger.models import EntityModel, TransactionModel

    call_command("migrate", verbosity=0)
    user = get_user_model().objects.create_user(username="demo")
    co = EntityModel.create_entity(
        name="Northline", use_accrual_method=True, admin=user, fy_start_month=1
    )
    co.populate_default_coa(activate_accounts=True)
    led = co.create_ledger("Main", posted=True)
    roles = [
        "asset_ca_cash",
        "asset_ca_recv",
        "in_operational",
        "ex_regular",
        "lia_cl_acc_payable",
        "lia_cl_other",
    ]
    acc = [
        co.get_coa_accounts(active=True).filter(role=x).is_role_default().get()
        for x in roles
    ]
    for account, title in zip(acc, names):
        account.name = title
        account.save(update_fields=["name"])
    ids = [a.pk for a in acc]

    def replay():
        with transaction.atomic():
            for i, (key, dt, dr, cr, amt, label) in enumerate(fixture(), 1):
                txs = [
                    dict(account=acc[a], amount=amt, description=label, tx_type=side)
                    for a, side in [(dr, "debit"), (cr, "credit")]
                ]
                led.commit_txs(
                    je_timestamp=dt.replace(tzinfo=timezone.utc),
                    je_txs=txs,
                    je_posted=True,
                    je_desc=key,
                )
                if i % 1000 == 0:
                    log(i, time.monotonic() - start)
                    if interrupt:
                        os._exit(77)

    def read():
        connection.close()
        for k, dt, a, side, amount in (
            TransactionModel.objects.filter(journal_entry__posted=True)
            .order_by()
            .values_list(
                "journal_entry__description",
                "journal_entry__timestamp",
                "account_id",
                "tx_type",
                "amount",
            )
            .iterator()
        ):
            yield k, dt, ids.index(a), amount if side == "debit" else -amount
else:
    from beancount import loader
    from beancount.core.data import Transaction

    def replay():
        with (path / "book.bean").open("x") as f:
            for name in names:
                f.write(f"2022-01-01 open {name} USD\n")
            for k, dt, dr, cr, amt, label in fixture():
                f.write(
                    f'{dt.date()} * "{label}" "{k}"\n  {names[dr]}  {amt} USD\n  {names[cr]}  -{amt} USD\n'
                )
                if interrupt and k == "T000999":
                    f.flush()
                    os.fsync(f.fileno())
                    os._exit(77)
        global entries
        entries, errors, _ = loader.load_file(str(path / "book.bean"))
        if errors:
            raise ValueError(errors[:2])

    def read():
        for t in entries:
            if isinstance(t, Transaction):
                for p in t.postings:
                    yield t.narration, t.date, names.index(p.account), p.units.number


start = time.monotonic()
if sys.argv[4:] == ["--duplicate"]:
    outcome = {"engine": engine, "unique_input_ids": n, "attempted": n + 1}
    try:
        replay()
    except Exception as error:
        if engine != "python-accounting" or "UNIQUE constraint failed" not in str(
            error
        ):
            raise
        outcome["rejection"] = str(error).splitlines()[0]
    saved = list(read())
    outcome["rows_saved"] = len(saved)
    outcome["duplicate_postings"] = len(saved) - len(
        {(k, dt, a) for k, dt, a, _ in saved}
    )
    assert len(saved) == (0 if engine == "python-accounting" else 2 * n + 2)
    (base / "results" / f"{run}.json").write_text(json.dumps(outcome, indent=2) + "\n")
    log(outcome)
    sys.exit(0)
replay()
posted = time.monotonic()
log("posted", posted - start)
observed = {}
for key, dt, a, value in read():
    key2 = (key, dt.strftime("%Y-%m-%d"), a)
    if key2 in observed:
        raise ValueError("duplicate posting")
    observed[key2] = value
read_at = time.monotonic()
peak = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
annual = defaultdict(lambda: [0] * len(names))
digest = hashlib.sha256()
for k, dt, dr, cr, amt, label in fixture():
    digest.update(f"{k},{dt},{dr},{cr},{amt},{label}\n".encode())
    for a, expected in [(dr, amt), (cr, -amt)]:
        value = observed.pop((k, dt.strftime("%Y-%m-%d"), a))
        if value != expected:
            raise ValueError((k, value, expected))
        annual[dt.year][a] += int(value * 100)
if observed:
    raise ValueError("extra lines")
out = dict(
    engine=engine,
    n=n,
    post_s=round(posted - start, 3),
    read_s=round(read_at - posted, 3),
    peak_mib=round(peak / (1048576 if sys.platform == "darwin" else 1024), 2),
    file_bytes=sum(f.stat().st_size for f in path.iterdir()),
    annual_cents=annual,
    fixture=digest.hexdigest(),
    matched=2 * n,
)
(base / "results" / f"{run}.json").write_text(json.dumps(out, indent=2))
log(out)
