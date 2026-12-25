"""Run test commands with their own PostgreSQL 16 process and synthetic template."""

import os
import secrets
import socket
import subprocess
import sys
import tempfile
from contextlib import contextmanager
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
AUDIT = ROOT / "data/migration-audit"
BIN = AUDIT / "pg-tools/local/bin"
TRYTON = ROOT / "data/tryton/venv/bin"


@contextmanager
def cluster():
    if not (BIN / "pg_ctl").is_file():
        raise SystemExit(
            "Install the test PostgreSQL 16 tools with benchmarks/test_postgres.sh first."
        )
    AUDIT.mkdir(mode=0o700, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="isolated-", dir=AUDIT) as tmp:
        root = Path(tmp)
        pg = root / "database"
        conf = root / "tryton.conf"
        auth = root / "admin.pass"
        secret = root / "pg.pass"
        password = secrets.token_hex(24)
        secret.write_text(password + "\n")
        auth.write_text(secrets.token_urlsafe(36) + "\n")
        secret.chmod(0o600)
        auth.chmod(0o600)
        with socket.socket() as sock:
            sock.bind(("127.0.0.1", 0))
            port = sock.getsockname()[1]
        if not 49152 <= port <= 65535:
            raise RuntimeError("Expected a private test port")
        (root / "port").write_text(str(port))
        conf.write_text(
            f"[database]\nuri=postgresql://tryton:{password}@127.0.0.1:{port}/\npath={root}\nlist=False\n[email]\nuri=\n"
        )
        conf.chmod(0o600)
        env = {
            k: v
            for k, v in os.environ.items()
            if not k.startswith(("PG", "TRYTON", "LEDGERARCHIVE_TEST_CLUSTER", "OWNBOOK_TEST_CLUSTER"))
        }
        env.update(OWNBOOK_TEST_CLUSTER=str(root), OWNBOOK_ENGINE="tryton")
        admin = {**env, "TRYTOND_CONFIG": str(conf), "TRYTONPASSFILE": str(auth)}

        def run(*args, environ=env):
            subprocess.run(
                args, cwd=ROOT, env=environ, check=True, stdout=subprocess.DEVNULL
            )

        run(
            BIN / "initdb",
            "-D",
            pg,
            "-U",
            "tryton",
            "-A",
            "scram-sha-256",
            "--pwfile",
            secret,
            "--encoding=UTF8",
            "--locale=C",
            "--no-sync",
        )
        with (pg / "postgresql.conf").open("a") as f:
            f.write(
                f"\nlisten_addresses='127.0.0.1'\nport={port}\nunix_socket_directories=''\nmax_prepared_transactions=64\n"
            )
        ctl = BIN / "pg_ctl"
        try:
            run(ctl, "-D", pg, "-l", root / "server.log", "-w", "start")
            run(
                BIN / "createdb",
                "-h",
                "127.0.0.1",
                "-p",
                str(port),
                "-U",
                "tryton",
                "la_template",
                environ={**env, "PGPASSWORD": password},
            )
            print("Preparing disposable PostgreSQL 16 and Tryton template", flush=True)
            cmd = [
                TRYTON / "trytond-admin",
                "-d",
                "la_template",
                "--email",
                "la_template@example.invalid",
            ]
            run(*cmd, "--all", "-p", environ=admin)
            run(
                *cmd,
                "--activate-dependencies",
                "-u",
                "account_invoice",
                "account_statement",
                "account_payment",
                "account_invoice_history",
                "account_invoice_correction",
                "account_dunning",
                "account_asset",
                "account_statement_rule",
                environ=admin,
            )
            run(TRYTON / "python", "-B", "tryton_engine/template.py", environ=admin)
            (root / "initialized").touch()
            yield env
        finally:
            if (pg / "postmaster.pid").exists():
                run(ctl, "-D", pg, "-m", "fast", "-w", "stop")


def execute(commands):
    with cluster() as env:
        for args in commands:
            subprocess.run([sys.executable, "-B", *args], env=env, cwd=ROOT, check=True)


if __name__ == "__main__":
    args = sys.argv[1:]
    if args[:2] != ["-m", "unittest"] and not (
        args
        and args[0]
        in (
            "benchmarks/check_import_book.py",
            "benchmarks/check_quickbooks_files.py",
            "benchmarks/check_qbo_workflow.py",
        )
    ):
        raise SystemExit("Supply -m unittest or an import browser check.")
    execute([args])
