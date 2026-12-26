"""Public Intuit form bodies from REA plus a separate synthetic ledger. No live access."""

import json
import tempfile
from contextlib import closing
from pathlib import Path
from unittest.mock import patch

from qbo_reference_replay import ROOT, sample

import archive
import connectors
import import_review
import operations
import portable
import qbo_backup
from tests.test_qbo_backup import END, FILE, START
from tests.test_source_forms import Orders


def main():
    src = Orders()
    public = {}
    ids = {}
    for kind in ("Estimate", "PurchaseOrder"):
        response, ids[kind] = sample(ROOT / "data", kind, "QueryResponse")
        raw = response["QueryResponse"][kind][0]
        public[kind] = raw
        src.rows[kind].append(raw)

    def fetch(path, params, accept="application/json"):
        if path in (f"{k.lower()}/{r['Id']}/pdf" for k, r in public.items()):
            raise ValueError("Public example does not include a PDF")
        return src(path, params, accept)

    out = ROOT / "output/qbo-preservation"
    out.mkdir(exist_ok=True, parents=True)
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        folder = root / "synthetic"
        folder.mkdir()
        capture = qbo_backup.Capture(folder, "123", "sandbox", START, END, fetch)
        capture.meta.update(sample=True, evidence=ids)
        capture.meta["limitations"] = [
            *qbo_backup.GAPS,
            "Training sample. One public Intuit example per form type. All postings, other documents and available files are synthetic.",
        ]
        with patch.object(qbo_backup, "signed_file", return_value=FILE):
            capture.run()
        zipfile = out / "Forms-synthetic.zip"
        with closing(archive.connect(root / "source.sqlite")) as db:
            key = connectors.store(db, connectors.QBO, folder)
            check = import_review.verify_workspace(db, key, root)
            with zipfile.open("wb") as file:
                portable.write_zip(db, key, file)
        with closing(archive.connect(root / "restore.sqlite")) as db:
            portable.import_zip(db, zipfile, key)
            assert not import_review.checked_receipt(db, key)
            stage = root / "verified"
            stage.mkdir()
            restored = import_review.verify_workspace(db, key, stage)
            assert check["forms"] == restored["forms"]
            snap = restored["snapshot"]
            controls, _ = archive.read(db, snap)
            book = operations.initialize(
                root, "Form replay", source=(db, snap, controls["qbo"]["roles"])
            )
            state = operations.snapshot(root / (book + ".sqlite"))
            assert len(state["acts"]) == 5 and not state["drafts"]
            for kind, expected in public.items():
                row = next(
                    r
                    for r in state["sourceForms"]
                    if r["kind"] == kind and r["sourceId"] == expected["Id"]
                )
                rawfile = capture.meta["datasets"][kind]["responses"][0]["path"]
                assert (
                    json.loads((folder / rawfile).read_bytes())["QueryResponse"][kind][
                        -1
                    ]
                    == expected
                )
                normalized = json.loads(json.dumps(expected), parse_float=str)
                assert row["raw"] == normalized and row["reason"] and not row["files"]
                assert (
                    row["party"]
                    == expected["CustomerRef" if kind == "Estimate" else "VendorRef"][
                        "name"
                    ]
                )
                if kind == "Estimate":
                    assert (
                        row["status"] == "Closed"
                        and row["links"][0]["sourceId"] == "103"
                    )
                    assert row["links"][0]["activity"] is None
                else:
                    assert not row["status"]
        (out / "Forms-synthetic.id.txt").write_text(key + "\n")
        print(
            json.dumps(
                dict(
                    evidence=ids,
                    forms=restored["forms"],
                    postingsBeforeDraft=len(state["acts"]),
                    restored=True,
                    live=False,
                ),
                indent=2,
            )
        )


if __name__ == "__main__":
    main()
