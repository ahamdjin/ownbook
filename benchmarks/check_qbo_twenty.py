"""Exercise the actual local Twenty workspace provisioner using the synthetic browser ZIP.

This is an opt-in integration check on the configured OwnBook Mac. The
dedicated QA registry and Compose volumes stay isolated under their own ID.
The normal provisioner briefly pauses the primary worker during installation.
"""

import argparse
from contextlib import ExitStack, contextmanager
import hashlib
import json
import os
from pathlib import Path
import socket
import subprocess
import sys
import threading
import time
from unittest.mock import patch
import zipfile

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import uvicorn
import app, crm, workspace, ledger_views, operations, qbo_backup
from twenty.launch import sign_in_url
from check_qbo_workflow import check_book
from qbo_offline_check import check_export

LAB = ROOT / "data/qa-qbo-twenty"
BOOKS = LAB / "workspaces"
FLOW = ROOT / "output/qbo-preservation/workflow"
PROOF = FLOW / "connected"
DEMO = FLOW / "round-trip"
NAME = "Recovery test"


def fingerprint(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


@contextmanager
def local(registry):
    # The browser alone maps 8317 onto this private socket. Never bind over the user's server.
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        app_instance = app.create_app(BOOKS, 8317, [], registry=registry)
        server = uvicorn.Server(
            uvicorn.Config(
                app_instance, log_level="error", access_log=False, lifespan="off"
            )
        )
        thread = threading.Thread(
            target=server.run, kwargs={"sockets": [sock]}, daemon=True
        )
        thread.start()
        try:
            for _ in range(400):
                if server.started:
                    break
                time.sleep(0.02)
            assert server.started
            yield sock.getsockname()[1]
        finally:
            server.should_exit = True
            thread.join(15)
            assert not thread.is_alive()


def run_browser(registry, phase, archive_id, before=None):
    with local(registry) as port:
        config = dict(
            port=port,
            phase=phase,
            before=before,
            name=NAME,
            archive=str(DEMO / "backup.zip"),
            capture=archive_id,
            login=sign_in_url(),
            output=str(PROOF),
        )
        subprocess.run(
            ["node", ROOT / "benchmarks/check_qbo_twenty.mjs"],
            input=json.dumps(config),
            text=True,
            check=True,
            timeout=920,
        )


def inspect(registry):
    (file,) = [p for p in BOOKS.glob("*.sqlite") if p.stem != registry.primary]
    b = registry.business(file.stem)
    assert b.root.parent == LAB / "businesses" and b.port >= 18327
    b.verify()
    state = operations.snapshot(file)
    assert state["company"]["name"] == NAME
    expected = ledger_views.project(file.stem, state)
    token = workspace.active.set(b)
    try:
        directory = crm.directory()
        for kind, rows in expected.items():
            seen = ledger_views.existing(kind)
            assert len(seen) == len(rows), (kind, len(seen), len(rows))
            for row in rows:
                other = seen[row["id"]]
                diff = [k for k, v in row.items() if other.get(k) != v]
                assert not diff, (kind, row["name"], diff)
    finally:
        workspace.active.reset(token)
    report = operations.check(file)
    print(
        "Checked Twenty and ledger",
        report["entries"],
        "entries",
        len(expected["ledgerAccounts"]),
        "accounts",
        len(directory),
        "CRM records",
        flush=True,
    )
    return dict(
        entries=report["entries"],
        ledgerAccounts=len(expected["ledgerAccounts"]),
        directory=len(directory),
        contacts=len(state["contacts"]),
        linkedContacts=sum(bool(x.get("crm_id")) for x in state["contacts"]),
        openCents={
            a["num"]: a["balance"]
            for a in state["acts"]
            if a["num"] in ("10", "11", "13")
        },
        cashCents=state["reports"]["cash"]["closing"],
        origin=b.origin,
    )


def compare_archive(path, result, key):
    with (
        zipfile.ZipFile(DEMO / "backup.zip") as a,
        zipfile.ZipFile(path) as b,
    ):
        originals = {p for p in a.namelist() if p.startswith("capture/")}
        assert len(originals) == result["identicalArchiveFiles"]
        assert originals == {p for p in b.namelist() if p.startswith("capture/")}
        assert a.read("manifest.json") == b.read("manifest.json")
        assert all(a.read(p) == b.read(p) for p in originals)
        assert json.loads(b.read("receipt.json"))["capture"] == key
    return len(originals)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "phase", choices=["provision", "inspect", "settle", "reopen", "export"]
    )
    args = parser.parse_args()
    os.umask(0o077)
    assert not LAB.is_symlink() and LAB.resolve().parent == ROOT / "data"
    with zipfile.ZipFile(DEMO / "backup.zip") as z:
        key = (DEMO / "backup.id.txt").read_text().strip()
        result = json.loads((DEMO / "results.json").read_text())
        assert (
            result["synthetic"]
            and result["capture"]
            == key
            == json.loads(z.read("receipt.json"))["capture"]
        )
        assert json.loads(z.read("capture/source.json"))["company"] == "History fixture"
    if not LAB.exists():
        if args.phase != "provision":
            raise SystemExit("No test workspace yet")
        BOOKS.mkdir(parents=True, mode=0o700)
        operations.initialize(BOOKS, "Migration lab")
        (LAB / "twenty-auto-open").touch(mode=0o600)
    assert BOOKS.resolve() == LAB / "workspaces"
    registry = workspace.Registry(BOOKS, True)
    control = BOOKS / (registry.primary + ".sqlite")
    assert operations.snapshot(control)["company"]["name"] == "Migration lab"
    prior = fingerprint(control)
    PROOF.mkdir(parents=True, exist_ok=True)
    with ExitStack() as stack:
        for module in (crm, ledger_views):
            stack.enter_context(
                patch.object(module, "KEY", LAB / "offline" / module.KEY.name)
            )
        stack.enter_context(patch.object(qbo_backup, "configured", return_value=False))
        if args.phase == "export":
            run_browser(registry, args.phase, key)
            count = compare_archive(PROOF / "primary.zip", result, key)
            assert fingerprint(control) == prior
            print("PASS primary export", count, "identical files")
            return
        if args.phase == "provision":
            assert not list((LAB / "businesses").glob("*/port")), (
                "This run already has a business"
            )
            # Reserve the stopped QA workspaces' ports to prevent collisions.
            for p in (18325, 18326):
                sock = stack.enter_context(socket.socket())
                sock.bind(("127.0.0.1", p))
            run_browser(registry, args.phase, key)
        else:
            (marker,) = (LAB / "businesses").glob("*/ready")
            b = registry.business(marker.parent.name)
            assert b.root.parent == LAB / "businesses" and b.port >= 18327
            if args.phase == "reopen":
                b.compose("stop", "--timeout", "25")
                assert not b.compose("ps", "-q").strip()
            b.start()
            if args.phase != "inspect":
                before = inspect(registry)
                due = before["openCents"]
                assert due["11"] == 184999
                assert due["10"] in (150000, 0) and due["13"] in (15000, 0)
                assert before["entries"] == 5 + (not due["10"]) + (not due["13"])
                assert before["cashCents"] == 405001 - due["10"] + due["13"]
                if args.phase == "reopen":
                    assert before["entries"] == 7
                run_browser(registry, args.phase, key, before)
        proof = inspect(registry)
        assert fingerprint(control) == prior
        if args.phase != "inspect":
            expected = result["before" if args.phase == "provision" else "after"]
            (book,) = [p for p in BOOKS.glob("*.sqlite") if p != control]
            checked = check_book(book, args.phase != "provision")
            assert checked == expected
            proof.update(
                customFields=checked["customFields"],
                sourceLineFields=checked["sourceLineFields"],
            )
            for field in ("entries", "cashCents", "openCents"):
                assert proof[field] == expected[field], field
        if args.phase == "reopen":
            count = compare_archive(PROOF / "verified.zip", result, key)
            with zipfile.ZipFile(PROOF / "verified.zip") as b:
                downloads = {
                    name: fingerprint(PROOF / name)
                    for name in result["browserDownloads"]
                }
                proof.update(check_export(b, downloads), coldRestart=True)
                proof.update(identicalArchiveFiles=count, downloads=downloads)
        proof.update(
            synthetic=True, intuitConnected=False, twentyProvisioned=True, capture=key
        )
        (PROOF / (args.phase + ".json")).write_text(json.dumps(proof, indent=2) + "\n")
        print("PASS", args.phase, proof["openCents"], flush=True)


if __name__ == "__main__":
    main()
