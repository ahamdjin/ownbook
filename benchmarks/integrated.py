"""Time archive-to-book creation and the optional in-memory validation."""

import json
import sys
import tempfile
from pathlib import Path
from statistics import median
from time import perf_counter
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import archive
import book


def run(folder):
    raw = ["id,date,type,reference,name,memo,account,debit,credit"]
    for i in range(2000):
        day = f"{2022 + i % 5}-{1 + (i // 5) % 12:02}-{1 + (i // 60) % 26:02}"
        for name, value in [("Cash", "10.25,"), ("Fees", ",10.25")]:
            raw.append(f"T{i},{day},Sale,S{i},Sample,Service,{name},{value}")
    controls = dict(
        company="Synthetic",
        currency="USD",
        transactions=2000,
        lines=4000,
        movement={"Cash": "20500", "Fees": "-20500"},
        **{"from": "2022-01-01", "through": "2026-12-31"},
    )
    roles = {"Cash": "BANK", "Fees": "OPERATING_REVENUE"}
    db = archive.connect(folder / "archive.sqlite")
    durations = []
    original = book.audit

    def timed(*args):
        start = perf_counter()
        original(*args)
        durations.append(perf_counter() - start)

    try:
        key = archive.ingest(
            db, "journal-v1", "\n".join(raw).encode(), json.dumps(controls).encode()
        )
        path = folder / "book.sqlite"
        with patch.object(book, "audit", timed):
            start = perf_counter()
            result = book.build(db, key, roles, path, True)
            elapsed = perf_counter() - start
            for _ in range(2):
                assert result == book.build(db, key, roles, path, True)
        return {
            **result,
            "build_with_audit_s": round(elapsed, 4),
            "initial_audit_s": round(durations[0], 4),
            "median_audit_s": round(median(durations), 4),
            "book_bytes": path.stat().st_size,
            "files": sorted(p.name for p in folder.iterdir()),
        }
    finally:
        db.close()


if __name__ == "__main__":
    with tempfile.TemporaryDirectory() as tmp:
        print(json.dumps(run(Path(tmp)), indent=2))
