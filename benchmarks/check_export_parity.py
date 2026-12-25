"""Reconcile offline QuickBooks exports against a separately saved sandbox control."""

import argparse
import json
import sys
from collections import Counter, defaultdict
from contextlib import closing
from pathlib import Path
from tempfile import TemporaryDirectory

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import archive
import portable
import qbo_files
import qbo_migration
from check_import_book import test_export_file
from migration import verify
from qbo_files.test_files import upload


def summary(db, key):
    journal, raw = qbo_migration.convert(db, key)
    controls, rows = verify(journal, raw, "journal-v1")
    assert controls["qbo"]["environment"] == "sandbox"
    parties = qbo_migration.load(db, key)[2]
    batches = defaultdict(list)
    days = {}
    for _, uid, date, kind, _, _, _, account, debit, credit in rows:
        days[uid] = date
        batches[uid].append((date, kind, account, debit, credit))
    records = Counter()
    for uid, doc in controls["documents"].items():
        kind = doc["kind"]
        side = "Customer" if kind in ("Payment", "CreditMemo", "Invoice") else "Vendor"
        party = parties[side][doc["party_id"]].get("FullyQualifiedName") or doc["party"]
        remaining = doc.get("balance", doc.get("unapplied"))
        records[days[uid], kind, doc["reference"], party, doc["amount"], remaining] += 1
    return (
        (controls["qbo"]["realm"], controls["from"], controls["through"]),
        Counter(tuple(sorted(batch)) for batch in batches.values()),
        records,
        controls["movement"],
    )


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for flag in ("--exports", "--zip", "--id-file"):
        parser.add_argument(flag, type=Path, required=True)
    args = parser.parse_args()
    case = test_export_file(args.exports)
    assert not case["xero"] and case["details"]["companyType"] == "sandbox"
    files = [upload(p.name, p.read_bytes()) for p in map(Path, case["files"])]
    with TemporaryDirectory() as tmp:
        with closing(archive.connect(Path(tmp) / "manual.sqlite")) as db:
            key, review = qbo_files.save(db, dict(case["details"], confirmed=True, files=files))
            assert not review.get("blocked"), review.get("blocked")
            manual = summary(db, key)
        # The reference backup is opened only after closing the files-only database.
        with closing(archive.connect(Path(tmp) / "control.sqlite")) as db:
            key = portable.import_zip(db, args.zip, args.id_file.read_text().strip())
            reference = summary(db, key)
    for title, left, right in zip(
        ("company and dates", "grouped postings", "documents", "account movements"),
        manual, reference, strict=True,
    ):
        assert left == right, "Mismatch in " + title
        print("PASS", title, left.total() if isinstance(left, Counter) else len(left) if isinstance(left, dict) else "")


if __name__ == "__main__":
    main()
