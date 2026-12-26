"""Check the four unchanged public void responses in an isolated synthetic company."""

from contextlib import closing
from pathlib import Path
import io
import json
import sys
import tempfile
from unittest.mock import patch
import zipfile

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from qbo_reference_replay import sample
import archive
import import_review
import portable
import qbo_backup as b
import qbo_outcomes
from tests.test_qbo_history import History
from tests.test_qbo_backup import FILE, START, END


def main():
    source = History()
    refs = {}
    for name in sorted(qbo_outcomes.VOID_TYPES):
        payload, evidence = sample(ROOT / "data", name, "Voided")
        row = payload[name]
        refs[name] = dict(evidence=evidence, uid=row["Id"])
        source.rows.setdefault(name, []).append(row)
    with (
        tempfile.TemporaryDirectory() as tmp,
        patch.object(b, "signed_file", return_value=FILE),
    ):
        root = Path(tmp)
        src = root / "source"
        src.mkdir()
        capture = b.Capture(src, "123", "sandbox", START, END, source)
        capture.meta.update(
            sample=True,
            limitations=[
                "Four public void examples with synthetic company, links, reports and files.",
                *b.GAPS,
            ],
        )
        capture.run()
        stream = io.BytesIO()
        with closing(archive.connect(root / "capture.sqlite")) as db:
            key = b.c.store(db, b.c.QBO, src)
            import_review.verify_workspace(db, key, root)
            portable.write_zip(db, key, stream)
        with zipfile.ZipFile(stream) as z:
            verified = json.loads(z.read("receipt.json"))["workspaceVerification"]
            trace = verified["transactionIndex"]
            assert trace["counts"] == dict(posted=5, voided=4)
            for row in trace["records"]:
                if row["outcome"] != "voided":
                    continue
                assert row["id"] == refs[row["kind"]]["uid"]
                original = json.loads(
                    z.read("capture/" + row["file"]).splitlines()[row["record"] - 1]
                )
                assert original == source.rows[row["kind"]][-1]
        stream.seek(0)
        stage = root / "restore"
        stage.mkdir()
        with closing(archive.connect(root / "restored.sqlite")) as db:
            portable.import_zip(db, stream, key)
            report = import_review.verify_workspace(db, key, stage)
            assert report["transactionCounts"] == trace["counts"]
            assert (
                report["open_invoices_usd"] == "3349.99"
                and report["open_bills_usd"] == "150.00"
            )
            assert report["journals"] == 5 and report["history"]["transactions"] == 0
        print(
            json.dumps(
                dict(
                    environment="offline synthetic ledger",
                    examples=refs,
                    outcomes=trace["counts"],
                    zipReopened=True,
                ),
                indent=2,
            )
        )


if __name__ == "__main__":
    main()
