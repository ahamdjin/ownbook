"""Open Twenty with a private local registry and verify a newly created ledger."""

import argparse
import base64
import json
import os
import subprocess
import sys
import tempfile
from contextlib import nullcontext
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import check_qbo_twenty

import crm
import operations
import qbo_backup
import workspace
from twenty.launch import sign_in_url


def settle(path, entries):
    """Apply payments twice with the same request ID in the disposable book."""
    from decimal import Decimal

    from tests.test_accounting_api import api, test_server

    auth = api.issue(path.parent, path.stem, "write")
    base = "/books/" + path.stem
    settled = []
    changes = {}
    current = operations.snapshot(path)
    period = (min(a["day"] for a in current["acts"]), max(current["today"], max(a["day"] for a in current["acts"])))
    before = operations.snapshot(path, *period)["reports"]
    with test_server.serve(path.parent) as port:
        for kind, endpoint in (("Invoice", "receipts"), ("Bill", "bill-payments")):
            state = test_server.http(port, auth, base)
            doc = next(
                a for a in state["acts"] if a["kind"] == kind and a["balance"] > 0
            )
            bank = next(a["id"] for a in state["accounts"] if a["role"] == "BANK")
            amount = format(Decimal(doc["balance"]) / 100, ".2f")
            payload = {
                "request": "qa-settlement-" + kind,
                "version": state["company"]["version"],
                "day": state["today"],
                "bank": bank,
                "contact": doc["contact"],
                "amount": amount,
                "allocations": [{"id": doc["id"], "amount": amount}],
            }
            sign = 1 if kind == "Invoice" else -1
            changes[bank] = changes.get(bank, 0) + sign * doc["balance"]
            role = "RECEIVABLE" if kind == "Invoice" else "PAYABLE"
            account = next(a["id"] for a in state["accounts"] if a["role"] == role)
            changes[account] = -sign * doc["balance"]
            for _ in range(2):
                test_server.http(port, auth, base + "/" + endpoint, payload)
            settled.append(doc["id"])
    after = operations.snapshot(path, *period)
    trial = {r["id"]: r["net"] for r in after["reports"]["trial"]}
    assert trial == {r["id"]: r["net"] + changes.get(r["id"], 0) for r in before["trial"]}
    assert after["reports"]["pl"] == before["pl"]
    assert sum(trial.values()) == 0
    print("PASS bank, AR, AP, all trial accounts and unchanged profit after retries", changes)
    for target in settled:
        assert next(a["balance"] for a in after["acts"] if a["id"] == target) == 0
    proof = operations.check(path)
    assert proof["tryton"]["postedMoves"] == proof["entries"] == entries + 2
    print(
        "PASS invoice and bill settled, both retries deduplicated",
        proof["entries"],
        "entries",
    )


def open_reports(backup, folder):
    # Reconstructed CSVs from sandbox JSON. Never call these actual dashboard exports.
    import csv
    import zipfile
    from decimal import Decimal

    paths = []
    with zipfile.ZipFile(backup) as src:

        def records(key):
            return map(json.loads, src.read("capture/" + key + ".jsonl").splitlines())

        for title, kind, contact in [
            ("Open Invoices", "invoice", "Customer"),
            ("Unpaid Bills", "bill", "Vendor"),
        ]:
            names = {
                r["Id"]: r.get("FullyQualifiedName") or r["DisplayName"]
                for r in records(contact.lower())
            }
            path = folder / (title + ".csv")
            with path.open("w", newline="") as handle:
                out = csv.writer(handle)
                out.writerow(["Date", "Num", contact, "Due Date", "Open Balance"])
                count = 0
                for row in records(kind):
                    if Decimal(str(row["Balance"])) > 0:
                        out.writerow(
                            [
                                row["TxnDate"],
                                row.get("DocNumber", ""),
                                names[row[contact + "Ref"]["value"]],
                                row.get("DueDate", ""),
                                row["Balance"],
                            ]
                        )
                        count += 1
                print(title, count, "from API records")
            paths.append(str(path))
    return paths


def sandbox_reports(backup, folder):
    """Serialize stored Intuit report cells to CSV for combined-path regression tests."""
    import csv
    import zipfile

    from qbo_reports import sections

    paths = open_reports(backup, folder)
    with zipfile.ZipFile(backup) as src:
        capture = json.loads(src.read("capture/source.json"))
        assert capture["environment"] == "sandbox"
        for key, label in [
            ("JournalReport", "Journal"),
            ("GeneralLedger", "General Ledger"),
            ("AccountList", "Account List"),
            ("TrialBalance", "Trial Balance"),
        ]:
            path = folder / (label + ".csv")
            with path.open("w", newline="") as stream:
                writer = csv.writer(stream)
                header = None
                count = 0
                for response in capture["datasets"][key]["responses"]:
                    if response.get("status", 200) != 200:
                        continue
                    data = json.loads(src.read("capture/" + response["path"]))
                    columns = [c["ColTitle"] for c in data["Columns"]["Column"]]
                    if header is None:
                        header = columns
                        writer.writerow(header)
                    assert columns == header
                    for _, raw in sections(data["Rows"].get("Row", [])):
                        values = [v.get("value", "") for v in raw]
                        if not any(values):
                            continue
                        if key == "GeneralLedger" and values[0] == "Beginning Balance":
                            # The API divides the full year into windows. Never discard a monetary opening.
                            assert not any(values[1:])
                            continue
                        writer.writerow(values)
                        count += 1
                assert count
                print(label, count, "from API report cells")
            paths.append(str(path))
    return paths


def changed_reference(folder):
    """Change one invoice reference only in a disposable reconstructed journal."""
    import csv

    source = folder / "Journal.csv"
    with source.open(newline="") as f:
        rows = list(csv.reader(f))
    kind = rows[0].index("Transaction Type")
    num = rows[0].index("Num")
    for row in rows[1:]:
        if row[kind] == "Invoice" and row[num]:
            row[num] += "-wrong-document"
            break
    else:
        raise AssertionError("The comparison fixture needs a numbered invoice.")
    invalid = folder / "wrong-reference" / source.name
    invalid.parent.mkdir()
    with invalid.open("w", newline="") as f:
        csv.writer(f).writerows(rows)
    return str(invalid)


def test_export_file(path):
    """Read only the explicitly listed test-company files. Never glob a Downloads folder."""
    request = json.loads(path.read_text())
    assert request["testCompany"] is True
    assert request["provider"] in ("quickbooks", "xero")
    if request["provider"] == "quickbooks":
        assert request["details"].get("companyType", "production") in ("sandbox", "production")
    files = []
    for name, digest in request["sha256"].items():
        from hashlib import sha256

        f = path.parent / name
        assert f.name == name and f.is_file() and not f.is_symlink()
        assert sha256(f.read_bytes()).hexdigest() == digest, "Test export changed"
        files.append(str(f.resolve()))
    assert files
    expected = request["expected"]
    assert {
        "journals",
        "source_lines",
        "debits_usd",
        "credits_usd",
        "open_invoices_usd",
        "open_bills_usd",
    } <= expected.keys()
    return {
        "files": files,
        "details": request["details"],
        "xero": request["provider"] == "xero",
        "expected": expected,
    }


def restore_download(folder, path):
    """Re-open the exact UI download in an independent database after shutting down its server."""
    from contextlib import closing

    import archive
    import portable
    import qbo_migration
    import xero_migration

    receipt = json.loads((folder / "check.json").read_text())
    expected = receipt["capture"]
    with closing(archive.connect(folder / "restore" / "fresh.sqlite")) as db:
        key = portable.import_zip(db, folder / "download.zip", expected)
        assert key == expected
        convert = xero_migration.translate if receipt["xero"] else qbo_migration.convert
        journal, controls = convert(db, key)[:2]
        restored = json.loads(controls)
        from migration import cents, parse

        rows = list(parse(journal, "journal-v1"))
        assert len(rows) == receipt["proof"]["source_lines"]
        assert len({row[1] for row in rows}) == receipt["proof"]["journals"]
        for index, field in [(8, "debits_usd"), (9, "credits_usd")]:
            assert sum(row[index] for row in rows) == cents(receipt["proof"][field])
        for kind, field in [
            ("Invoice", "open_invoices_usd"),
            ("Bill", "open_bills_usd"),
        ]:
            actual = sum(
                cents(d["balance"])
                for d in restored["documents"].values()
                if d["kind"] == kind
            )
            assert actual == cents(receipt["proof"][field])
        # Compare the recovered source against the actual browser-created book,
        # including fully settled documents and individual account movements.
        state = operations.snapshot(path, restored["from"], restored["through"])
        actual = {a["num"]: a for a in state["acts"]}
        assert len(actual) == len(state["acts"])
        assert set(actual) == {r[1] for r in rows}
        assert all(actual[r[1]]["day"] == r[2] for r in rows)
        for number, doc in restored["documents"].items():
            remaining = doc["balance"] if "balance" in doc else doc["unapplied"]
            assert actual[number]["total"] == cents(doc["amount"])
            assert actual[number]["balance"] == cents(remaining)
        totals = {a["name"]: a["net"] for a in state["reports"]["trial"]}
        assert all(
            totals.get(name) == cents(value)
            for name, value in restored["movement"].items()
        )
        print(
            "PASS independent restore against reopened book",
            len(actual),
            "entries",
            len(restored["documents"]),
            "documents",
            len(restored["movement"]),
            "account balances",
        )


def main():
    parser = argparse.ArgumentParser()
    method = parser.add_mutually_exclusive_group()
    method.add_argument("--sandbox", action="store_true")
    parser.add_argument("--save-sandbox", type=Path, help="New private folder for a verified sandbox backup")
    method.add_argument(
        "--exports",
        type=Path,
        help="Test-company input manifest with hashes and independent controls",
    )
    parser.add_argument("--vendor-reports", type=Path, help="Unmodified QBO report set and controls to match with a saved sandbox ZIP")
    parser.add_argument("--staged", action="store_true", help="Add the four QBO exports in manifest order")
    parser.add_argument("--destinations", action="store_true",
                        help="Check source rows, fields and accounting tabs on both synthetic book layouts")
    method.add_argument("--manual", action="store_true")
    method.add_argument("--xero-files", action="store_true")
    method.add_argument(
        "--xero-connected-demo",
        action="store_true",
        help="Use the installed Xero SDK with an offline HTTP transport and supplement with a trial balance",
    )
    parser.add_argument("--zip", type=Path)
    parser.add_argument("--id-file", type=Path)
    parser.add_argument(
        "--settle",
        action="store_true",
        help="Test local payments on an offline invoice and bill",
    )
    parser.add_argument(
        "--check-open",
        action="store_true",
        help="Derive test reports from a sandbox backup",
    )
    parser.add_argument(
        "--check-reports",
        action="store_true",
        help="Cross-check six CSVs reconstructed from a sandbox archive",
    )
    parser.add_argument(
        "--reuse-uploads",
        action="store_true",
        help="Save manual uploads first and select them again without resending file contents",
    )
    parser.add_argument(
        "--accounting-only", action="store_true",
        help="Use the same accounting screens directly on a temporary port, without the Twenty shell",
    )
    parser.add_argument(
        "--low-space", action="store_true",
        help="Simulate a full database volume on the first verification only",
    )
    args = parser.parse_args()
    if args.destinations and not (args.accounting_only and (args.manual or args.xero_files)):
        parser.error("--destinations requires --accounting-only and a built-in manual fixture")
    if args.staged and not args.exports:
        parser.error("--staged requires --exports")
    if args.vendor_reports and (not args.zip or not args.id_file or args.check_reports or args.check_open or args.xero_connected_demo or args.sandbox or args.manual or args.xero_files or args.exports):
        parser.error("--vendor-reports needs only --zip and --id-file as its source")
    if args.save_sandbox and (not args.sandbox or args.save_sandbox.exists()):
        parser.error("Choose a new folder with --sandbox.")
    if args.sandbox and (args.accounting_only or args.low_space):
        parser.error("Use a saved sandbox ZIP for isolated recovery tests.")
    if args.low_space and args.check_reports and not args.reuse_uploads:
        parser.error("Use --reuse-uploads for the six-report storage recovery test.")
    if args.reuse_uploads and not (args.xero_connected_demo or args.check_reports):
        parser.error(
            "--reuse-uploads requires --check-reports or --xero-connected-demo"
        )
    if args.check_reports and (not args.zip or args.check_open):
        parser.error("--check-reports requires a sandbox ZIP and includes --check-open")
    if args.check_open and not args.zip:
        parser.error("--check-open needs a saved sandbox ZIP")
    if args.settle and args.sandbox:
        parser.error("Restore the sandbox ZIP offline to test payments.")
    assert os.environ.get("OWNBOOK_ENGINE") == "tryton"
    config = {"sandbox": args.sandbox, "direct": args.accounting_only, "lowSpace": args.low_space}
    if args.manual or args.xero_files or args.exports or args.xero_connected_demo:
        if args.exports:
            config.update(test_export_file(args.exports))
            if args.staged:
                assert not config["xero"] and len(config["files"]) == 4
                config["staged"] = True
        if args.zip or args.id_file:
            parser.error("Choose only one source.")
    elif args.sandbox:
        if args.zip or args.id_file:
            parser.error("Choose only one source.")
        os.environ["OWNBOOK_QBO_ENVIRONMENT"] = "sandbox"
        qbo_backup.use_local_sandbox(ROOT / "data/qbo-sandbox-account")
        if qbo_backup._sandbox is None:
            raise ValueError("Requires the dedicated local sandbox connection")
    else:
        if not args.zip or not args.id_file:
            parser.error("Choose --sandbox or supply --zip and --id-file")
        config.update(
            archive=str(args.zip.resolve()), digest=args.id_file.read_text().strip()
        )

    with tempfile.TemporaryDirectory() as temp:
        folder = Path(temp)
        with (
            patch.object(crm, "KEY", folder / "offline.key"),
            patch.object(check_qbo_twenty, "BOOKS", folder),
        ):
            original = operations.initialize(folder, "Isolated migration test")
            if args.manual or args.xero_files:
                from qbo_files.test_files import fixture

                if args.xero_files:
                    from xero_files.test_files import example

                    data = example()
                    config["xero"] = True
                else:
                    data = fixture()
                if args.destinations:
                    from preservation.test_import_destinations import enriched
                    config["destinations"] = True
                    data = enriched(args.xero_files)
                uploads = []
                for item in data.pop("files"):
                    path = folder / item["name"]
                    path.write_bytes(base64.b64decode(item["data"]))
                    uploads.append(str(path))
                config.update(files=uploads, details=data)
            config["out"] = str(folder)
            if args.vendor_reports:
                import zipfile

                vendor = test_export_file(args.vendor_reports)
                details = vendor["details"]
                with zipfile.ZipFile(args.zip) as z:
                    meta = json.loads(z.read("capture/source.json"))
                assert not vendor["xero"] and meta["environment"] == details["companyType"] == "sandbox"
                assert details["companyId"] == meta["realm"]
                assert all(details[k] == meta[k] for k in ("company", "from", "through"))
                config.update(
                    reports=vendor["files"], expected=vendor["expected"], vendorReports=True,
                    reuse={k: meta[k] for k in ("company", "realm", "from", "through")},
                )
            if args.check_reports:
                config["reports"] = sandbox_reports(args.zip, folder)
                if args.reuse_uploads:
                    import zipfile

                    with zipfile.ZipFile(args.zip) as archive_zip:
                        meta = json.loads(archive_zip.read("capture/source.json"))
                    config["reuse"] = {
                        name: meta[name]
                        for name in ("company", "realm", "from", "through")
                    }
                else:
                    config["wrongReference"] = changed_reference(folder)
            if args.check_open:
                config["reports"] = open_reports(args.zip, folder)
            transport = nullcontext()
            if args.exports and not config["xero"]:
                # No sandbox connection can supply data for a manual test.
                assert qbo_backup._sandbox is None
                print("Checking original files with the QuickBooks connector disconnected", flush=True)
            if args.xero_connected_demo:
                from tests.xero_transport import TRIAL, connected_demo

                trial = folder / "Trial Balance.csv"
                trial.write_bytes(TRIAL)
                config.update(xero=True, connectedDemo=True, reports=[str(trial)])
                transport = connected_demo(folder)
                if args.reuse_uploads:
                    config["reuse"] = {"company": "Offline Xero demo", "realm": "demo"}
            if args.accounting_only:
                from tests.test_accounting_api import test_server
                endpoint = test_server.serve(folder)
            else:
                endpoint = check_qbo_twenty.local(workspace.Registry(folder, False))
            storage = nullcontext()
            if args.low_space:
                from tryton_engine import cluster
                original_probe = cluster.database_free_bytes
                first = True

                def probe():
                    nonlocal first
                    if first:
                        first = False
                        return 0
                    return original_probe()

                storage = patch.object(cluster, "database_free_bytes", side_effect=probe)
            with transport as calls, storage, endpoint as port:
                config.update(port=port, login=None if args.accounting_only else sign_in_url())
                subprocess.run(
                    ["node", "benchmarks/check_import_book.mjs"],
                    input=json.dumps(config),
                    text=True,
                    cwd=ROOT,
                    check=True,
                    timeout=1200,
                )
            if args.xero_connected_demo:
                from xerotrust.export import EXPORTS

                assert {k for k, _ in calls} == set(EXPORTS)
                assert [p["offset"] for k, p in calls if k == "Journals"] == [0, 2, 4]
                assert [p["page"] for k, p in calls if k == "Invoices"] == [1, 2, 3]
                print(
                    "PASS offline pyxero tenant and pagination",
                    len(EXPORTS),
                    "categories",
                )
            (folder / "restore").mkdir()
            (path,) = (p for p in folder.glob("*.sqlite") if p.stem != original)
            if args.vendor_reports:
                import archive
                import portable
                import qbo_files
                from contextlib import closing
                from hashlib import sha256

                with closing(archive.connect(folder / "restore" / "manual.sqlite")) as db:
                    key = portable.import_zip(db, folder / "manual.zip", (folder / "manual.id").read_text())
                    for source in vendor["files"]:
                        raw = Path(source).read_bytes()
                        assert qbo_files.original(db, key, sha256(raw).hexdigest())[0] == raw
                    print("PASS independent restore of file-only backup, all originals intact")
            restore_download(folder, path)
            if args.save_sandbox:
                args.save_sandbox.mkdir(mode=0o700)
                for filename in ("download.zip", "check.json"):
                    with (args.save_sandbox / filename).open("xb") as out:
                        out.write((folder / filename).read_bytes())
            state = operations.snapshot(path)
            proof = operations.check(path)
            assert proof["entries"] == len(state["acts"]) > 0
            assert proof["tryton"]["postedMoves"] == proof["entries"]
            if args.destinations:
                from unittest import TestCase
                from preservation.test_import_destinations import check_book
                check_book(TestCase(), operations.snapshot(path, "2026-01-01", "2026-12-31"), args.xero_files)
                print("PASS exact postings, party and payment links, custom field scope, tab projections and product IDs")
            if args.settle:
                settle(path, proof["entries"])
            assert not operations.snapshot(folder / (original + ".sqlite"))["acts"]
            print(
                "PASS reopened Tryton book and unchanged original",
                proof["entries"],
                "entries",
            )


if __name__ == "__main__":
    if "OWNBOOK_TEST_CLUSTER" not in os.environ and "--help" not in sys.argv:
        from isolated_tryton import execute

        execute([["benchmarks/check_import_book.py", *sys.argv[1:]]])
        raise SystemExit(0)
    main()
