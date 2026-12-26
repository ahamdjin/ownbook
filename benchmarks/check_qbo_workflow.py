"""Isolated browser round trip with synthetic QuickBooks replies and real local books.

Run from OwnBook after building web/. All writes go to temporary directories,
except optional browser evidence in a newly created output folder. This never
connects to Intuit or provisions a Twenty server.
"""

import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
from unittest.mock import patch
import zipfile

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import operations
import qbo_backup
from tests.test_qbo_aging import detail, summary
from tests.test_qbo_backup import END, ENV, crm, response, server
from tests.test_qbo_balances import FieldHistory
from tests.test_qbo_history import FROM


class SyntheticCompany(FieldHistory):
    def __init__(self, root):
        super().__init__()
        self.root = root

    def projects(self, variables, basic):
        from preservation.test_projects import page

        assert variables == {"first": 50, "after": None} and not basic
        return page([{"id": "841", "name": "Studio renovation", "customer": {"id": "A"}}])

    def __call__(self, path, params, accept="application/json"):
        if path == "query" and "FROM Attachable " in params["query"]:
            self.rows["Attachable"][0]["Size"] = (
                (self.root / "attachment.png").stat().st_size
            )
        if path.endswith("/pdf"):
            assert accept == "application/pdf"
            files = {
                "invoice/10/pdf": "invoice1.pdf",
                "invoice/11/pdf": "invoice2.pdf",
                "payment/12/pdf": "payment.pdf",
                "estimate/10/pdf": "estimate.pdf",
            }
            return response((self.root / files[path]).read_bytes())
        reports = {
            "reports/AgedReceivables": lambda: summary("Customer", [("A", 334999)]),
            "reports/AgedPayables": lambda: summary("Vendor", [("V", 15000)]),
            "reports/AgedReceivableDetail": lambda: detail(
                "Customer",
                [("10", "A", "Invoice", 150000), ("11", "A", "Invoice", 184999)],
            ),
            "reports/AgedPayableDetail": lambda: detail(
                "Vendor", [("13", "V", "Bill", 15000)]
            ),
        }
        if path in reports:
            assert params["report_date"] == END
            return response(reports[path]())
        return super().__call__(path, params, accept)


def browser(root, port, route, step, **params):
    cli = Path.home() / ".codex/skills/playwright/scripts/playwright_cli.sh"
    cmd = (
        [str(cli)]
        if cli.is_file()
        else [
            "npx",
            "--offline",
            "--yes",
            "--package",
            "@playwright/cli",
            "playwright-cli",
        ]
    )

    def run(*args):
        proc = subprocess.run(
            [*cmd, *args],
            cwd=root,
            env={
                **os.environ,
                "npm_config_offline": "true",
                "PLAYWRIGHT_CLI_SESSION": f"books-{port}",
            },
            capture_output=True,
            text=True,
            timeout=90,
        )
        result = proc.stdout.split("### Ran Playwright code")[0]
        if proc.returncode or "### Error" in proc.stdout:
            raise RuntimeError((result + proc.stderr)[:1500])
        return result

    print("Browser", step, flush=True)
    origin = f"http://127.0.0.1:{port}"
    config = dict(origin=origin, step=step, fromDate=FROM, through=END, **params)
    script = Path(__file__).with_suffix(".js").read_text()
    run("open", origin + route)
    try:
        result = run(
            "run-code",
            "async page => {const config="
            + json.dumps(config)
            + ";\n"
            + script
            + "\n}",
        )
        assert "workflow-ok" in result, result[:300]
        if step == "capture":
            return re.search(r"workflow-ok ([a-f0-9]{64})", result)[1]
    except Exception:
        print(run("snapshot")[-1700:], file=sys.stderr)
        raise
    finally:
        run("close")


def check_book(book, paid):
    state = operations.snapshot(book)
    if os.environ.get("OWNBOOK_ENGINE") == "tryton":
        assert state["engine"] == "Tryton / PostgreSQL"
    records = {a["num"]: a for a in state["acts"]}
    expected = 7 if paid else 5
    assert (
        operations.check(book)["entries"]
        == len(state["acts"])
        == len(records)
        == expected
    )
    assert state["company"]["name"] == "Recovery test"
    due = {n: records[n]["balance"] for n in ("10", "11", "13")}
    assert due == {
        "10": 0 if paid else 150000,
        "11": 184999,
        "13": 0 if paid else 15000,
    }, due
    assert state["reports"]["cash"]["closing"] == (405001 if paid else 270001)
    assert len(records["10"]["detail"]["sourceFiles"]) == 2
    assert len(records["12"]["detail"]["sourceFiles"]) == 1
    assert len(state["customFields"]) == 4
    custom = {
        x["label"]: x["value"]
        for item in state["contacts"] + [a["detail"] for a in state["acts"]]
        for x in item.get("custom", {}).values()
    }
    assert custom == {
        "Customer code": "000043",
        "Preferred": "false",
        "PO reference": "P-012",
        "Project phase": "0",
    }
    (line,) = records["10"]["detail"]["sourceLineFields"]
    assert (
        line["value"] == "A-001"
        and line["pointer"] == "/Line/0/CustomField/0"
        and not line["print"]
    )
    assert not state["drafts"]
    if paid:
        for n, value in (("10", 150000), ("13", 15000)):
            assert len(records[n]["links"]) == 2
            assert sum(link["amount"] == value for link in records[n]["links"]) == 1
    return dict(
        engine=state.get("engine","Python Accounting"),
        entries=expected,
        openCents=due,
        cashCents=state["reports"]["cash"]["closing"],
        customFields=len(state["customFields"]),
        sourceLineFields=[line],
    )


def execute(root):
    source = root / "source"
    dest = root / "restored"
    with (
        patch.dict(os.environ, ENV),
        patch.object(qbo_backup, "connection", return_value=SyntheticCompany(root)),
        patch.object(
            qbo_backup,
            "signed_file",
            side_effect=lambda _: (root / "attachment.png").read_bytes(),
        ),
        server.serve(source) as port,
    ):
        key = browser(root, port, "/backups", "capture")
    assert not list(source.glob("*.sqlite"))
    (root / "backup.id.txt").write_text(key + "\n")
    with (
        patch.object(qbo_backup, "configured", return_value=False),
        server.serve(dest) as port,
    ):
        browser(root, port, "/twenty/migration", "restore", key=key)
    paths = list(dest.glob("*.sqlite"))
    assert len(paths) == 2
    (book,) = [
        f for f in paths if operations.snapshot(f)["company"]["name"] == "Recovery test"
    ]
    (sample,) = [f for f in paths if f != book]
    untouched = hashlib.sha256(sample.read_bytes()).digest()
    before = check_book(book, False)
    with server.serve(dest) as port:
        browser(root, port, "/twenty/invoices", "settle")
    with server.serve(dest) as port:
        browser(root, port, "/twenty/invoices", "reopen", key=key)
    after = check_book(book, True)
    assert set(paths) == set(dest.glob("*.sqlite"))
    assert hashlib.sha256(sample.read_bytes()).digest() == untouched
    with (
        zipfile.ZipFile(root / "backup.zip") as a,
        zipfile.ZipFile(root / "verified.zip") as b,
    ):
        assert a.read("manifest.json") == b.read("manifest.json")
        original = {p for p in a.namelist() if p.startswith("capture/")}
        assert original == {p for p in b.namelist() if p.startswith("capture/")}
        assert all(a.read(p) == b.read(p) for p in original)
        r = json.loads(b.read("receipt.json"))
        assert key == r["capture"]
        assert r["verifiedFiles"] == len(original)
        project = json.loads(b.read("capture/project.jsonl"))
        assert project["Name"] == "Studio renovation"
        assert project["CustomerRef"]["value"] == "A"
        assert r["recordLinks"]["unresolved"] == 0
        assert r["customFields"]["values"] == 5
        assert b"A-001" in b.read("Browse/Custom fields/values.jsonl")
        assert r["documents"]["requested"] == r["documents"]["saved"] == 5
        payloads = [b.read(p) for p in original if p.startswith("capture/files/")]
        assert len(payloads) == 5
        for filename in (
            "attachment.png",
            "invoice1.pdf",
            "invoice2.pdf",
            "payment.pdf",
            "estimate.pdf",
        ):
            assert (root / filename).read_bytes() in payloads
        for filename in ("attachment.png", "invoice1.pdf", "payment.pdf"):
            assert (root / ("download-" + filename)).read_bytes() == (
                root / filename
            ).read_bytes()
        report = r["workspaceVerification"]
        proof = report["balanceProof"]
        assert (proof["openingDate"], proof["closingDate"]) == ("2026-01-31", END)
        accounts = {row["id"]: row for row in proof["accounts"]}
        assert len(accounts) == 8
        for row in accounts.values():
            for side in ("opening", "closing"):
                point = row[side]
                if point["source"] is not None:
                    assert point["source"] == point["comparable"]
        assert accounts["2"]["opening"]["source"] == "4500.00"
        assert accounts["2"]["closing"]["source"] == "3349.99"
        assert accounts["4"]["closing"]["source"] == "-150.00"
        for role in ("Customer", "Vendor"):
            for level in ("summary", "detail"):
                assert report["aging"][role][level]["state"] == "matched"
        gaps = [x["name"] for x in r["coverage"] if x["state"] != "saved"]
        assert set(gaps) == {"InventoryAdjustment", "ChangeOrder"}
        return dict(
            synthetic=True,
            intuitConnected=False,
            twentyProvisioned=False,
            capture=key,
            identicalArchiveFiles=len(original),
            sourceFiles=r["documents"]["saved"],
            browserDownloads=["invoice1.pdf", "attachment.png", "payment.pdf"],
            archivedFieldValues=5,
            aging=report["aging"],
            balances=proof,
            before=before,
            after=after,
            gaps=gaps,
            archiveOnly=[
                x["name"]
                for x in r["coverage"]
                if x["count"] and x["use"] == "Archive only"
            ],
        )


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--evidence", type=Path, help="New folder for anonymous synthetic results"
    )
    args = parser.parse_args()
    if args.evidence and args.evidence.exists():
        parser.error("Choose a new output directory")
    with tempfile.TemporaryDirectory(prefix="qbo-workflow-") as d:
        root = Path(d)
        with (
            patch.object(crm, "KEY", root / "offline.key"),
            patch.object(
                qbo_backup,
                "connection",
                side_effect=AssertionError("Unexpected request to Intuit"),
            ),
        ):
            results = execute(root)
        if args.evidence:
            args.evidence.mkdir(parents=True)
            for f in root.iterdir():
                if f.suffix in (".zip", ".txt", ".png") and f.name not in {
                    "attachment.png",
                    "download-attachment.png",
                }:
                    shutil.copyfile(f, args.evidence / f.name)
            (args.evidence / "results.json").write_text(
                json.dumps(results, indent=2) + "\n"
            )
        print("PASS synthetic UI round trip", results["before"], results["after"])


if __name__ == "__main__":
    if os.getenv("OWNBOOK_ENGINE") == "tryton" and "OWNBOOK_TEST_CLUSTER" not in os.environ and "--help" not in sys.argv:
        from isolated_tryton import execute

        execute([["benchmarks/check_qbo_workflow.py", *sys.argv[1:]]])
    else:
        main()
