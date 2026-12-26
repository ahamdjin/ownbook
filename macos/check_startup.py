"""Check saved-book startup decisions without opening a real book or Docker."""
import os
from pathlib import Path
import runpy
import subprocess
from textwrap import dedent
from tempfile import TemporaryDirectory
from unittest.mock import Mock, patch

import sys
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from twenty import business
from macos.preview_runtime import configure_desktop_worker


def check_worker(folder):
    # Execute the staged command against a disposable BullMQ double. Fail if
    # startup touches any other queue or removes a business schedule.
    root = Path(__file__).resolve().parents[1]
    compose = (root / "twenty/compose.yaml").read_text()

    def replace(name, old, new):
        nonlocal compose
        assert name == "twenty/compose.yaml" and compose.count(old) == 1
        compose = compose.replace(old, new)

    configure_desktop_worker(replace)
    shared, worker = compose.split("\n  worker:\n")
    assert 'MARKETPLACE_CATALOG_SYNC_CRON_ENABLED: "false"' in shared
    assert "    init: true" in worker
    script = dedent(worker.split("      - |\n", 1)[1].split("\n    environment:", 1)[0])
    assert script.endswith("exec node dist/queue-worker/queue-worker")
    stub = folder / "node_modules/bullmq/index.js"
    stub.parent.mkdir(parents=True)
    stub.write_text("""
        exports.Queue = class {
          constructor(name, {connection}) {
            console.log(name, connection.host, connection.port);
          }
          async removeJobScheduler(id) { console.log(id); }
          async close() { console.log("closed"); }
        };
    """)
    entry = folder / "dist/queue-worker/queue-worker"
    entry.parent.mkdir(parents=True)
    entry.write_text('console.log("started");')
    result = subprocess.run(
        ["/bin/sh", "-ec", script], cwd=folder, text=True, check=True,
        env={"PATH": os.environ["PATH"], "REDIS_URL": "redis://redis:6379"},
        stdout=subprocess.PIPE, timeout=10,
    )
    assert result.stdout.splitlines() == [
        "cron-queue redis 6379", "MarketplaceCatalogSyncCronJob", "closed", "started"
    ]
    print("PASS desktop worker removes only the obsolete marketplace schedule before startup")

def check(folder):
    with patch.object(business, "DATA", folder), patch.dict(
        os.environ, {"LA_PREFIX": "ownbook-preview", "LA_DOCKER_CONTEXT": "offline"},
        clear=True,
    ):
        launcher = runpy.run_path(str(Path(__file__).resolve().with_name("first_run.py")))
        with patch.object(sys, "platform", "darwin"), patch("subprocess.run") as run:
            launcher["check_accounting_libraries"]()
            args = run.call_args.args[0]
            assert str(args[0]).endswith("engine/bin/python")
            assert args[1:4] == ("-I", "-B", "-c") and "psycopg" in args[4]
            run.side_effect = OSError("missing interpreter")
            try:
                launcher["check_accounting_libraries"]()
            except RuntimeError as exc:
                assert "accounting libraries" in str(exc)
            else:
                raise AssertionError("Accepted missing accounting libraries")
        print("PASS isolated accounting preflight and error handling")
        primary = launcher["Primary"]()
        calls = []

        def record(*args):
            calls.append((args, os.getenv("LA_DB_CURRENT"), os.getenv("LA_WORKER_SKIP_CRON")))

        primary.compose = record
        def start(before, after, flags, **options):
            calls.clear()
            with patch.object(primary, "database_identity", side_effect=[before, after]):
                primary.start(**options)
            assert calls[0][0][-2:] == ("db", "redis")
            assert len(calls) == 2 and calls[1][1:] == flags
            assert "LA_DB_CURRENT" not in os.environ and "LA_WORKER_SKIP_CRON" not in os.environ

        start(None, "new", (None, None))
        primary.remember_database()
        start("new", "new", (None, None))  # No workspace binding.
        (folder / "workspace").write_text("demo")
        start("new", "new", ("true", "false"))
        start("new", "new", ("true", None), routes_updated=True)
        start("replacement", "replacement", (None, None))
        try:
            start("new", "changed", ("true", "false"))
        except RuntimeError as exc:
            assert "database changed" in str(exc)
        else:
            raise AssertionError("Accepted a database change during startup")
        print("PASS first launch, unbound book, restart, routes, replacement and mid-start change")

        # Queue Stop during a migration. A safe exit requires its completion
        # but must not continue into signup or write a workspace marker.
        first = folder / "first"
        first.mkdir()
        control = launcher["control"]
        read_fd, write_fd = os.pipe()
        stages = []
        def migrate(self):
            os.write(write_fd, b"stop\n")
            stages.append("committed")
        try:
            with patch.object(control, "stream", read_fd), patch.dict(
                launcher["Primary"].configure.__globals__, DATA=first
            ), patch.object(business.Business, "start", migrate, create=False):
                primary.root = first
                primary.compose = Mock(return_value="running")
                primary.database_identity = Mock(return_value="new")
                primary.onboard = Mock()
                try:
                    primary.configure()
                except SystemExit as error:
                    assert error.code == 0
                else:
                    raise AssertionError("Ignored Stop during provisioning")
                assert stages == ["committed"]
                primary.onboard.assert_not_called()
                assert not (first / "workspace").exists()
        finally:
            os.close(read_fd)
            os.close(write_fd)
        print("PASS Stop finishes active migrations before exit and skips onboarding")

if __name__ == "__main__":
    with TemporaryDirectory() as temp:
        check_worker(Path(temp))
        check(Path(temp))
