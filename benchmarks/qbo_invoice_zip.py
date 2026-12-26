"""Create a portable offline demo with one public Intuit invoice and simulated ledger inputs."""

from qbo_reference_replay import ROOT, sample
import copy
import tempfile
from contextlib import closing
from pathlib import Path

import archive
import connectors
import operations
import portable
import qbo_backup
import qbo_migration
from tests.test_qbo_backup import Source, response


def main():
    example, evidence = sample(ROOT / "data", "Invoice", "UnitPrice")
    invoice = example["Invoice"]
    src = Source()
    for name in qbo_migration.TXNS:
        src.rows[name] = []
    src.rows["Invoice"] = [invoice]
    src.rows["Vendor"] = []
    src.rows["Customer"] = [
        dict(
            Id=invoice["CustomerRef"]["value"],
            DisplayName=invoice["CustomerRef"]["name"],
        )
    ]
    src.rows["Attachable"] = []
    src.rows["Account"][2]["Name"] = "Sales income"
    src.rows["Account"][-1] = dict(
        Id="7", Name="Sales tax payable", AccountType="Other Current Liability"
    )
    src.rows["Item"] = []
    for row in invoice["Line"]:
        if "SalesItemLineDetail" in row:
            details = row["SalesItemLineDetail"]
            src.rows["Item"].append(
                dict(
                    Id=details["ItemRef"]["value"],
                    Name=details["ItemRef"]["name"],
                    Type="NonInventory",
                    UnitPrice=details["UnitPrice"],
                    Taxable=True,
                    IncomeAccountRef=dict(value="3"),
                )
            )
    src.rows["Estimate"] = [
        dict(
            Id="100",
            TotalAmt=362.07,
            PrivateNote="Synthetic linked estimate for testing only",
        )
    ]
    for report in src.reports.values():
        template = report["Rows"]["Row"][0]
        report["Rows"]["Row"] = []
        for account, dr, cr in [
            ("2", "362.07", ""),
            ("3", "", "335.25"),
            ("7", "", "26.82"),
        ]:
            record = copy.deepcopy(template)
            cells = record["ColData"]
            cells[0]["value"] = invoice["TxnDate"]
            cells[1]["id"] = invoice["Id"]
            cells[2]["value"] = invoice["DocNumber"]
            cells[3]["id"] = invoice["CustomerRef"]["value"]
            cells[4]["id"] = account
            cells[5]["value"] = dr
            cells[6]["value"] = cr
            report["Rows"]["Row"].append(record)

    def get(path, params, accept="application/json"):
        if path == "companyinfo/123":
            return response(dict(CompanyInfo=dict(CompanyName="Sample · Invoice 1037")))
        if path.endswith("/pdf"):
            raise ValueError("No PDF included with the published example")
        if path.startswith("reports/") and path not in [
            "reports/TrialBalance",
            "reports/GeneralLedger",
            "reports/JournalReport",
        ]:
            raise ValueError("Report not simulated in this sample")
        if path == "reports/TrialBalance":
            src.opening = (
                {"2": "362.07", "3": "-335.25", "7": "-26.82"}
                if params["end_date"] == "2014-09-30"
                else {}
            )
        return src(path, params, accept)

    out = ROOT / "output/qbo-preservation"
    out.mkdir(exist_ok=True, parents=True)
    with tempfile.TemporaryDirectory() as tmp:
        d = Path(tmp)
        folder = d / "source"
        folder.mkdir()
        capture = qbo_backup.Capture(
            folder, "123", "sandbox", "2014-09-01", "2014-09-30", get
        )
        capture.meta.update(
            sample=True,
            evidence=evidence,
            limitations=[
                "Public Intuit invoice. All other company data and ledger postings are simulated. PDF unavailable."
            ],
        )
        capture.run()
        with closing(archive.connect(d / "demo.sqlite")) as db:
            key = connectors.store(db, connectors.QBO, folder)
            with (out / "Invoice-1037-demo.zip").open("wb") as stream:
                portable.write_zip(db, key, stream)
        with closing(archive.connect(d / "restored.sqlite")) as db:
            portable.import_zip(db, out / "Invoice-1037-demo.zip", key)
            check = qbo_migration.migrate(db, key, d / "verified.sqlite")
            assert check["open_invoices_usd"] == "362.07"
            snap = db.execute("SELECT id FROM sources").fetchone()[0]
            controls, _ = archive.read(db, snap)
            book_id = operations.initialize(
                d, "Demo", True, (db, snap, controls["qbo"]["roles"])
            )
        state = operations.snapshot(d / (book_id + ".sqlite"))
        assert len(state["products"]) == 3 and len(state["acts"]) == 1
        data = state["acts"][0]
        assert data["balance"] == 36207 and len(data["detail"]["items"]) == 4
        assert data["detail"]["sourceLinks"] == invoice["LinkedTxn"]
        (out / "Invoice-1037-demo.id.txt").write_text(key + "\n")
        print(key, data["balance"], len(state["products"]))


if __name__ == "__main__":
    main()
