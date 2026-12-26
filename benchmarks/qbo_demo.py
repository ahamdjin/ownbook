"""Reproducible offline QBO example. All HTTP calls are intercepted by requests_mock."""

import json
import os
import sys
import tempfile
from pathlib import Path
from time import perf_counter

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import archive
import connectors
from qbo_migration import migrate
from tests.test_qbo import big_fixture, capture, fixture


def run(folder, large=False):
    rows, reports = fixture()
    if large:
        big_fixture(rows, reports)
    db = archive.connect(folder / "archive.sqlite")
    try:
        start = perf_counter()
        with tempfile.TemporaryDirectory(dir=folder) as temp:
            package = Path(temp) / "capture"
            package.mkdir()
            capture(package, rows, reports, Path(temp) / "mock.token")
            key = connectors.store(db, connectors.QBO, package)
        captured = perf_counter()
        path = folder / "book.sqlite"
        report = migrate(db, key, path)
        finished = perf_counter()
        before = path.read_bytes()
        if migrate(db, key, path) != report or path.read_bytes() != before:
            raise ValueError("Replay changed the book")
        archive.render(db, report["snapshot"], folder / "review.html")
        report.update(
            test_data="Synthetic QBO responses only",
            invoices=len(rows["Invoice"]),
            replay_byte_identical=True,
            book_bytes=len(before),
            capture_seconds=round(captured - start, 3),
            migration_seconds=round(finished - captured, 3),
        )
        (folder / "result.json").write_text(json.dumps(report, indent=2) + "\n")
        print(json.dumps(report, indent=2))
    finally:
        db.close()


if __name__ == "__main__":
    os.umask(0o077)
    output = Path(sys.argv[1])
    output.mkdir(parents=True)
    run(output, "--large" in sys.argv[2:])
