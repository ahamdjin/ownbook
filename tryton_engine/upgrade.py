"""Stage and verify an unchanged local sample before switching its accounting backend."""

from contextlib import closing
import hashlib
import os
import re
import sqlite3
import sys

import ledger_views
import operations
from migration import require
from twenty.workspace_config import BOOK_PORT
from tryton_engine import ROOT, STORE, LABEL, PROJECTION, bind


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def compare(source, stage):
    before = operations.snapshot(source)
    after = operations.snapshot(stage)
    require(after.pop("engine") == LABEL, "Expected Tryton")
    require(before == after, "App state differs after migration")
    require(
        ledger_views.project(source.stem, before)
        == ledger_views.project(source.stem, after),
        "Twenty projection differs",
    )
    baseline = operations.check(source)
    proof = operations.check(stage)
    require(
        proof.pop("tryton")["postedMoves"] == baseline["entries"], "Incomplete ledger"
    )
    require(
        proof.pop("engine") == LABEL and baseline == proof,
        "Ledger counts or checks differ",
    )
    print(
        "All workspace fields, journal lines, balances, actions and Twenty rows matched",
        baseline,
    )


def stage_sample(source, stage):
    require(not stage.exists(), "Staged file already exists")
    with closing(sqlite3.connect(source.as_uri() + "?mode=ro", uri=True)) as old:
        require(
            old.execute("SELECT sample,version,source FROM company").fetchall()
            == [(1, 0, None)]
            and not old.execute("SELECT 1 FROM actions").fetchone(),
            "Expected untouched sample",
        )
        with closing(sqlite3.connect(stage)) as new, new:
            new.executescript(PROJECTION)
            bind(new, source.stem)
            tables = old.execute(
                "SELECT name,sql FROM sqlite_master WHERE type='table' ORDER BY rowid"
            ).fetchall()
            skip = {
                "recyclable",
                "user",
                "currency",
                "recycled",
                "reporting_period",
                "category",
                "entity",
                "balance",
                "tax",
                "line_item",
                "assignment",
            }
            created = {
                r[0]
                for r in new.execute(
                    "SELECT name FROM sqlite_master WHERE type='table'"
                )
            }
            for name, sql in tables:
                if name in skip:
                    continue
                require(re.fullmatch("[a-z_]+", name), "Unexpected table")
                if name not in created:
                    new.execute(sql)
                cols = [r[1] for r in new.execute(f'PRAGMA table_info("{name}")')]
                fields = ",".join(f'"{col}"' for col in cols)
                values = ",".join("?" for _ in cols)
                rows = old.execute(f'SELECT {fields} FROM "{name}" ORDER BY rowid')
                new.executemany(f'INSERT INTO "{name}" VALUES({values})', rows)
            require(
                not new.execute("PRAGMA foreign_key_check").fetchall(),
                "Broken workspace references",
            )
    with operations.transaction(stage, True):
        pass
    compare(source, stage)


def main():
    os.umask(0o077)
    key = sys.argv[1]
    require(re.fullmatch("[a-f0-9]{32}", key), "Invalid workspace")
    source = ROOT / "data/workspaces" / (key + ".sqlite")
    stamp = digest(source)
    work = STORE / "upgrade" / key
    work.mkdir(parents=True, exist_ok=True)
    stage = work / "staged.sqlite"
    if sys.argv[2:] == ["stage"]:
        stage_sample(source, stage)
        require(digest(source) == stamp, "Source changed")
        (work / "original.sha256").write_text(stamp)
    elif sys.argv[2:] == ["activate"]:
        import socket

        with socket.socket() as s:
            require(s.connect_ex(("127.0.0.1", BOOK_PORT)) != 0, "Stop the app first")
        require((work / "original.sha256").read_text() == stamp, "Source has changed")
        compare(source, stage)
        require(digest(source) == stamp, "Source changed")
        os.link(source, work / "original.sqlite")
        os.replace(stage, source)
        print("Original preserved", work / "original.sqlite")
    else:
        raise ValueError("Use stage or activate")


if __name__ == "__main__":
    main()
