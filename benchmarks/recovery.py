"""Abruptly exit an isolated import worker halfway through a new, synthetic book."""

import json
import sqlite3
import subprocess
from datetime import datetime
from pathlib import Path

base = Path(__file__).resolve().parent
res = {}
for name, table in [
    ("python-accounting", "ledger"),
    ("django-ledger", "django_ledger_transactionmodel"),
    ("beancount", None),
]:
    python = base / ".envs" / name / "bin/python"
    run = "interrupted-" + name + "-" + datetime.now().strftime("%Y%m%d%H%M%S%f")
    proc = subprocess.run(
        [python, "-B", "bench.py", name, "2000", run, "--interrupt"],
        cwd=base,
        timeout=90,
    )
    assert proc.returncode == 77, (name, proc.returncode)
    path = base / "work" / run
    if table:
        with sqlite3.connect(
            (path / "data.sqlite").as_uri() + "?mode=rw", uri=True
        ) as conn:
            status = conn.execute("PRAGMA integrity_check").fetchone()[0]
            (rows,) = conn.execute("SELECT COUNT(*) FROM " + table).fetchone()
            assert rows == 0 and status == "ok"
            res[name] = dict(integrity_check=status, remaining_postings=rows)
    else:
        code = """from beancount import loader
from beancount.core.data import Transaction
import sys, json
entries,errors,_=loader.load_file(sys.argv[1])
print(json.dumps(dict(errors=len(errors),accepted_journals=sum(isinstance(t,Transaction) for t in entries))))"""
        res[name] = json.loads(
            subprocess.check_output([python, "-B", "-c", code, path / "book.bean"])
        )
        assert res[name] == dict(errors=0, accepted_journals=1000)
print(res)
(base / "results" / "interruption.json").write_text(json.dumps(res, indent=2) + "\n")
