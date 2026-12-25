"""Tryton owns posting. SQLite holds the existing app model and its checked projection."""

from collections import defaultdict
from contextlib import contextmanager, closing
from decimal import Decimal
import fcntl
import hashlib
import json
import os
import re
import sqlite3
import subprocess
import uuid

from migration import require

from .cluster import LOCAL, ROOT, STORE, TEST

LABEL = "Tryton / PostgreSQL"


def enabled():
    return os.getenv("OWNBOOK_ENGINE", os.getenv("LEDGERARCHIVE_ENGINE")) == "tryton"


def uses_native_writer(folder):
    """Resolve once by destination for both preview verification and creation.

    The managed workspace tree always uses Tryton, including calls from a
    process without the launcher environment. Existing books use their marker.
    """
    return enabled() or folder.resolve().is_relative_to((ROOT / "data/workspaces").resolve())


def invoke(action, **payload):
    require(
        (STORE / "initialized").exists(),
        "Start the local Tryton engine before posting.",
    )
    env = {
        key: value
        for key, value in os.environ.items()
        if key in ("PATH", "HOME", "LANG", "TMPDIR", "LC_ALL", "TZ")
    }
    if TEST is not None:
        env["OWNBOOK_TEST_CLUSTER"] = str(STORE)
    try:
        run = subprocess.run(
            [LOCAL / "venv/bin/python", "-B", ROOT / "tryton_engine/gateway.py"],
            input=json.dumps(dict(payload, action=action)),
            text=True,
            capture_output=True,
            env=env,
            timeout=240,
        )
    except (OSError, subprocess.TimeoutExpired) as e:
        raise ValueError(
            "Tryton unavailable. Check the accounting database and retry."
        ) from e
    if run.returncode:
        if "psycopg.errors.DiskFull" in run.stderr or "No space left on device" in run.stderr:
            raise ValueError(
                "The accounting database is out of disk space. Keep the original backup. "
                "Restore free space and check the book before retrying."
            )
        error = (
            run.stderr.strip().splitlines()[-1].split(":")[0]
            if run.stderr.strip()
            else "EngineError"
        )
        error = (
            error if re.fullmatch(r"[a-zA-Z_][a-zA-Z0-9_.]+", error) else "EngineError"
        )
        if os.getenv("OWNBOOK_TEST_TRACE", os.getenv("LEDGERARCHIVE_TEST_TRACE")) == "1":
            (STORE / "test.log").write_text(
                re.sub(r"postgresql://[^\s]+", "[connection]", run.stderr)
            )
        raise ValueError(
            f"Tryton could not {action} this book ({error}). Check the local PostgreSQL service and book integrity."
        )
    return json.loads(run.stdout)


PROJECTION = """
CREATE TABLE account(id INTEGER PRIMARY KEY,account_code INTEGER UNIQUE NOT NULL,account_type TEXT NOT NULL);
CREATE TABLE archive_accounts(account_id INTEGER PRIMARY KEY REFERENCES account, original_name TEXT NOT NULL UNIQUE);
CREATE TABLE "transaction"(id INTEGER PRIMARY KEY,transaction_no TEXT UNIQUE NOT NULL,transaction_date TEXT NOT NULL,narration TEXT,reference TEXT);
CREATE TABLE ledger(id INTEGER PRIMARY KEY,transaction_id INTEGER NOT NULL REFERENCES "transaction",post_account_id INTEGER NOT NULL REFERENCES account,entry_type TEXT CHECK(entry_type IN ('DEBIT','CREDIT')),amount TEXT NOT NULL);
CREATE INDEX ledger_txn ON ledger(transaction_id);
CREATE TABLE archive_snapshot(snapshot TEXT PRIMARY KEY);
"""
BINDING = """
CREATE TABLE tryton_book(key TEXT PRIMARY KEY,tid TEXT,digest TEXT,preview INTEGER NOT NULL);
CREATE TABLE tryton_moves(txn INTEGER PRIMARY KEY REFERENCES "transaction",move INTEGER UNIQUE NOT NULL,number TEXT NOT NULL);
"""


def bind(db, key, preview=False):
    db.executescript(BINDING)
    db.execute("INSERT INTO tryton_book(key,preview) VALUES(?,?)", (key, int(preview)))


def exists(conn):
    return bool(
        conn.exec_driver_sql(
            "SELECT 1 FROM sqlite_master WHERE type='table' AND name='tryton_book'"
        ).first()
    )


def account(conn, name, role, ident=None):
    if ident is None:
        code = conn.exec_driver_sql(
            "SELECT coalesce(max(account_code),0)+1 FROM account"
        ).scalar_one()
        ident = conn.exec_driver_sql(
            "INSERT INTO account(account_code,account_type) VALUES(?,?)", (code, role)
        ).lastrowid
        conn.exec_driver_sql("INSERT INTO archive_accounts VALUES(?,?)", (ident, name))
    else:
        row = conn.exec_driver_sql(
            "SELECT account_type FROM account WHERE id=?", (ident,)
        ).first()
        require(row and row[0] == role, "Cannot change account type")
        conn.exec_driver_sql(
            "UPDATE archive_accounts SET original_name=? WHERE account_id=?",
            (name, ident),
        )
    return ident


def stage(conn, rows, ids):
    _, number, day, kind, ref, *_ = rows[0]
    require(
        len(rows) >= 2 and sum(r[8] - r[9] for r in rows) == 0, "Unbalanced transaction"
    )
    txn = conn.exec_driver_sql(
        'INSERT INTO "transaction"(transaction_no,transaction_date,narration,reference) VALUES(?,?,?,?)',
        (number, day, kind, ref),
    ).lastrowid
    lines = []
    for row in rows:
        dr, cr = row[8:10]
        require(
            min(dr, cr) == 0 and max(dr, cr) > 0, "Expected exactly one positive side"
        )
        lines.append(
            (
                txn,
                ids[row[7]],
                "DEBIT" if dr else "CREDIT",
                format(Decimal(dr + cr).scaleb(-2), ".2f"),
            )
        )
    conn.exec_driver_sql(
        "INSERT INTO ledger(transaction_id,post_account_id,entry_type,amount) VALUES(?,?,?,?)",
        lines,
    )
    return txn


def initialize(path, snapshot, roles, controls, rows):
    from sqlalchemy import URL, create_engine
    import book, relationships

    require(
        roles.keys() == controls["movement"].keys()
        and all(x in book.ROOTS for x in roles.values()),
        "Invalid account mapping",
    )
    if "qbo" in controls:
        require(
            roles == controls["qbo"]["roles"], "Account mapping differs from source"
        )
    if any(r[3] in relationships.TARGET for r in rows):
        require("documents" in controls, "Missing payment allocations")
    groups = defaultdict(list)
    for row in rows:
        require(row[8] + row[9] < 100_000_000_000, "Amount exceeds supported range")
        groups[row[1]].append(row)
    engine = create_engine(URL.create("sqlite", database=str(path)))
    try:
        with engine.begin() as conn:
            for stmt in PROJECTION.strip().splitlines():
                conn.exec_driver_sql(stmt)
            conn.exec_driver_sql("INSERT INTO archive_snapshot VALUES(?)", (snapshot,))
            if "documents" in controls:
                relationships.save(conn, controls)
            ids = {
                name: account(conn, name, role) for name, role in sorted(roles.items())
            }
            for group in groups.values():
                stage(conn, group, ids)
    finally:
        engine.dispose()


def payload(conn):
    from operations import chart, data, register

    company = conn.exec_driver_sql("SELECT name FROM company").scalar_one()
    accounts = list(chart(conn).values())
    parties = data(conn, "SELECT id,name FROM contacts ORDER BY id")
    entries = []
    acts = register(conn)
    parties_by_id = {r["id"]: r["contact"] for r in acts}
    for a in sorted(acts, key=lambda a: a["txn"]):
        entries.append(
            dict(
                id=a["txn"],
                number=a["num"],
                day=a["day"],
                ref=a["ref"],
                party=a["contact"] or parties_by_id.get(a.get("original")),
                due=a["due"],
                lines=[[l["account"], l["value"]] for l in a["lines"]],
            )
        )
    by_activity = {a["id"]: a["txn"] for a in acts}
    links = []
    for a in acts:
        if a.get("correction"):
            links.append([a["txn"], by_activity[a["offset"]], 0, a["correction"]])
        elif a["kind"] in ("Receipt", "Payment", "CreditMemo", "VendorCredit"):
            for link in a["links"]:
                if "members" in link:
                    # A single source payment can apply credits across many invoices.
                    # Keep group membership without inventing pairwise allocations.
                    for member in link["members"]:
                        links.append(
                            [
                                a["txn"],
                                by_activity[member["id"]],
                                link["amount"],
                                link["day"],
                                link["num"],
                                member["amount"],
                            ]
                        )
                else:
                    links.append(
                        [a["txn"], by_activity[link["id"]], link["amount"], link["day"]]
                    )
    return dict(
        company=company,
        accounts=accounts,
        parties=parties,
        entries=entries,
        links=sorted(links),
    )


def fingerprint(data):
    return hashlib.sha256(
        json.dumps(data, sort_keys=True, separators=(",", ":")).encode()
    ).hexdigest()


def state(conn):
    return dict(conn.exec_driver_sql("SELECT * FROM tryton_book").mappings().one())


def audit(conn):
    row = state(conn)
    data = payload(conn)
    require(
        row["digest"] == fingerprint(data), "Tryton projection changed outside posting"
    )
    if row["preview"]:
        return
    result = invoke("audit", key=row["key"], previous=row["tid"], **data)
    stored = {
        str(k): [i, n]
        for k, i, n in conn.exec_driver_sql("SELECT txn,move,number FROM tryton_moves")
    }
    require(stored == result["ids"], "Tryton move links differ")
    return result["proof"]


def record(file, tid):
    file.seek(0)
    file.write(tid)
    file.truncate()
    file.flush()
    os.fsync(file.fileno())


def resolve(file, path, key):
    file.seek(0)
    tid = file.read()
    if tid:
        with closing(sqlite3.connect(path.as_uri() + "?mode=ro", uri=True)) as db:
            current = db.execute("SELECT tid FROM tryton_book").fetchone()[0]
        invoke("resolve", key=key, tid=tid, commit=current == tid)
        record(file, "")


@contextmanager
def coordinate(conn, path, writing):
    """Serialize commit decisions and resolve any interrupted prepared transaction."""
    path = path.resolve()
    row = state(conn)
    key = row["key"]
    require(re.fullmatch("[0-9a-f]{32}", key), "Invalid Tryton workspace ID")
    conn.rollback()
    with os.fdopen(
        os.open(STORE / (key + ".pending"), os.O_CREAT | os.O_RDWR, 0o600), "r+"
    ) as marker:
        fcntl.flock(marker, fcntl.LOCK_EX)
        resolve(marker, path, key)
        conn.exec_driver_sql("BEGIN IMMEDIATE" if writing else "BEGIN")
        row = state(conn)
        try:
            if writing and row["tid"]:
                require(
                    row["digest"] == fingerprint(payload(conn)),
                    "Book projection changed outside Tryton",
                )
            yield
            if writing:
                data = payload(conn)
                digest = fingerprint(data)
                if digest != row["digest"]:
                    preview = bool(row["preview"])
                    tid = "la_" + key + "_" + uuid.uuid4().hex
                    if not preview:
                        if not row["tid"]:
                            invoke("create", key=key)
                        record(marker, tid)
                    ids = invoke(
                        "preview" if preview else "prepare",
                        key=key,
                        tid=tid,
                        previous=row["tid"],
                        **data,
                    )
                    require(
                        len(ids) == len(data["entries"]), "Incomplete Tryton posting"
                    )
                    for txn, (mid, number) in ids.items():
                        conn.exec_driver_sql(
                            "INSERT OR IGNORE INTO tryton_moves VALUES(?,?,?)",
                            (int(txn), mid, number),
                        )
                    stored = {
                        str(k): [i, n]
                        for k, i, n in conn.exec_driver_sql(
                            "SELECT txn,move,number FROM tryton_moves"
                        )
                    }
                    require(stored == ids, "Tryton move links differ")
                    conn.exec_driver_sql(
                        "UPDATE tryton_book SET tid=?,digest=?", (tid, digest)
                    )
            conn.commit()
        except BaseException:
            conn.rollback()
            raise
        finally:
            resolve(marker, path, key)
