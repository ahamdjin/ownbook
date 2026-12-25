"""Check the sample from the extracted download with only the installed Python runtime."""

import base64
import sys
from contextlib import closing
from pathlib import Path

sys.path.insert(0, str(Path.cwd()))
import archive
import connectors
import migration_extras
import qbo_files
import setup_book

assert not migration_extras.enabled()
setup_book.check_sources()
for repo in (connectors.QBO, connectors.XERO):
    connectors.check(repo)
folder = Path(sys.argv[1])
files = [
    dict(name=f.name, data=base64.b64encode(f.read_bytes()).decode())
    for f in sorted(folder.iterdir())
    if not f.name.startswith(".")
]
assert len(files) == 5
source = dict(
    company="Northline Consulting",
    companyId="987654",
    through="2026-12-31",
    confirmed=True,
    files=files,
)
source["from"] = "2026-01-01"
with closing(archive.connect(":memory:")) as db:
    first, review = qbo_files.save(db, source)
    assert not review.get("blocked"), review.get("blocked")
    assert review["transactions"] == 6
    assert review["openChecks"]["OpenInvoices"] == dict(count=2, cents=385000)
    assert review["openChecks"]["UnpaidBills"] == dict(count=1, cents=95000)
    assert first == qbo_files.save(db, source)[0]
    print(
        "Five files, six transactions. Open documents reconciled. Repeat upload matched."
    )
