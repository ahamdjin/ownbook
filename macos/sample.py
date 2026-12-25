"""Synthetic QuickBooks-shaped exports, never snapshots from the developer account."""

from base64 import b64decode
from pathlib import Path
import sys


def samples(folder):
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
    from qbo_files.test_files import fixture

    data = fixture()
    target = folder / "Sample import"
    target.mkdir()
    for item in data["files"]:
        (target / item["name"]).write_bytes(b64decode(item["data"]))
    (target / "Open Invoices.csv").write_text(
        "Open Invoices\nDate,Transaction Type,Num,Customer,Due Date,Open Balance\n"
        "12/02/2026,Invoice,INV-1042,Juniper Studio,12/31/2026,1500\n"
        "12/08/2026,Invoice,INV-1043,Willow Partners,,2350\n"
    )
    (target / "Unpaid Bills.csv").write_text(
        "Vendor,Bill no,Open Balance\nCedar Office,B-138,950\n"
    )
    assert len(list(target.iterdir())) == 5
