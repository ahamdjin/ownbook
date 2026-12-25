"""Compare a freshly reopened working book with both original trial balances."""

import hashlib
import json
from collections import Counter
from decimal import Decimal

from migration import cents, require
from qbo_reports import reconcile_checkpoint, trial_balances


def checkpoints(files, meta):
    from qbo_backup import prior_day
    from qbo_migration import filename

    def single(kind):
        (line,) = files[filename(kind)].splitlines()
        return json.loads(line, parse_float=Decimal)

    opening = prior_day(meta["from"])
    closing = meta["through"]
    return (
        single("CompanyInfo"),
        (opening, trial_balances(single("OpeningTrialBalance"), opening)),
        (closing, trial_balances(single("TrialBalance"), closing)),
    )


def verify(controls, rows, originals, accounts, acts, directory):
    """Run before publishing each destination, even after the preview succeeded."""
    from qbo_migration import dollars

    source = originals["Account"]
    company, opening, closing = originals["_checkpoints"]
    mapped = {local: uid for uid, local in directory.items() if local is not None}
    require(
        len(mapped) == sum(v is not None for v in directory.values()),
        "Multiple QuickBooks accounts map to one local account",
    )
    require(
        set(directory) == set(source) and set(mapped) <= set(accounts),
        "Working chart differs from the saved account directory",
    )
    for uid, name in controls["qbo"]["chart"].items():
        require(
            directory.get(uid) in accounts and accounts[directory[uid]]["name"] == name,
            "Working account mapping differs for " + uid,
        )

    # The engine may split a compound journal into several equal-side lines.
    # Compare debit and credit separately so offsetting errors cannot cancel.
    expected, actual = Counter(), Counter()
    for _, num, day, _, _, _, _, name, debit, credit in rows:
        expected[num, day, name, bool(debit)] += debit or credit
    journal = []
    documents = controls["documents"]
    for act in acts:
        num, day = act["num"], act["day"]
        if num in documents:
            doc = documents[num]
            due = doc["balance"] if "balance" in doc else doc["unapplied"]
            require(
                act["total"] == cents(doc["amount"]) and act["balance"] == cents(due),
                "Working document balance differs for " + num,
            )
            if "applied" in doc and num not in controls.get("creditGroups", {}):
                require(
                    Counter(
                        (link["num"], link["amount"], link["day"])
                        for link in act["links"]
                    )
                    == Counter(
                        (link["target"], cents(link["amount"]), day)
                        for link in doc["applied"]
                    ),
                    "Working payment allocations differ for " + num,
                )
        for line in act["lines"]:
            local, value = line["account"], line["value"]
            # Empty default accounts are created for missing roles in seed_import.
            require(local in mapped, "Unmapped account has a working posting")
            actual[num, day, accounts[local]["name"], value > 0] += abs(value)
            journal.append(
                (num, day, act["kind"], mapped[local], max(0, value), max(0, -value))
            )
    require(
        expected == actual and len(acts) == controls["transactions"],
        "Working postings differ from archived transactions",
    )

    result = {
        uid: dict(
            id=uid,
            name=obj.get("FullyQualifiedName") or obj["Name"],
            inBook=directory[uid] is not None,
        )
        for uid, obj in source.items()
    }
    for label, (day, reported) in (("opening", opening), ("closing", closing)):
        require(
            reported.keys() <= source.keys(),
            "Trial balance refers to an unknown account",
        )
        rollover = reconcile_checkpoint(
            journal, reported, day, source, company, "Working " + label
        )
        totals = Counter()
        for _, posted, _, uid, dr, cr in journal:
            if posted <= day:
                totals[uid] += dr - cr
        for uid, row in result.items():
            amount = reported.get(uid, 0)
            adjustment = amount - totals[uid]
            require(not adjustment or rollover, "Unexplained year-end adjustment")
            row[label] = dict(
                source=dollars(amount) if uid in reported else None,
                posted=dollars(totals[uid]),
                presentation=dollars(adjustment),
                comparable=dollars(totals[uid] + adjustment),
            )
    return dict(
        openingDate=opening[0],
        closingDate=closing[0],
        currency=controls["currency"],
        basis=controls["qbo"]["basis"],
        transactions=len(acts),
        accounts=sorted(
            result.values(), key=lambda row: (row["name"].casefold(), row["id"])
        ),
    )


def digest(key, snapshot, body):
    return hashlib.sha256((key + snapshot + body).encode()).hexdigest()


def save(db, key, snapshot, proof):
    db.execute("""CREATE TABLE IF NOT EXISTS checked_balances(
        capture TEXT PRIMARY KEY, snapshot TEXT, proof TEXT, checksum TEXT)""")
    body = json.dumps(proof, sort_keys=True)
    db.execute(
        "INSERT OR REPLACE INTO checked_balances VALUES(?,?,?,?)",
        (key, snapshot, body, digest(key, snapshot, body)),
    )


def read(db, key, snapshot=None):
    if not db.execute(
        "SELECT 1 FROM sqlite_master WHERE name='checked_balances'"
    ).fetchone():
        return None
    row = db.execute(
        """SELECT b.snapshot,b.proof,b.checksum FROM checked_balances b
        JOIN workspace_checks w ON b.capture=w.capture AND b.snapshot=w.snapshot
        WHERE b.capture=? AND w.version=1""",
        (key,),
    ).fetchone()
    if not row:
        return None
    saved, body, checksum = row
    require(
        (snapshot is None or saved == snapshot)
        and digest(key, saved, body) == checksum,
        "Balance comparison changed since verification",
    )
    return json.loads(body)
