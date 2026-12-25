"""Check saved-book startup decisions without opening a real book or Docker."""
import os
from pathlib import Path
import runpy
from tempfile import TemporaryDirectory
from unittest.mock import patch

import sys
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from twenty import business

def check(folder):
    with patch.object(business, "DATA", folder), patch.dict(
        os.environ, {"LA_PREFIX": "ownbook-preview", "LA_DOCKER_CONTEXT": "offline"},
        clear=True,
    ):
        launcher = runpy.run_path(str(Path(__file__).resolve().with_name("first_run.py")))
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

if __name__ == "__main__":
    with TemporaryDirectory() as temp:
        check(Path(temp))
