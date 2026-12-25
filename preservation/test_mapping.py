import io
import json
import tempfile
import unittest
from contextlib import closing
from pathlib import Path

import archive
import import_review
import operations
import portable
import qbo_files
import qbo_migration
import xero_files
import xero_migration
from preservation.mapping import revise
from preservation.reconciliation import ledger
from qbo_files.test_files import fixture, upload
from xero_files.test_files import example


class MappingTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.db = self.enterContext(closing(archive.connect(self.root / "db")))

    def test_legacy_header_rule_is_replayed_only_for_old_captures(self):
        from .mapping import capture, mapped_rows, prepare

        rows = [["Invoice Number", "Route"], ["INV-0001", "007"], ["INV-0002", "008"]]
        for source in ({"realm": "123"}, {"tenantId": "test"}):
            with self.subTest(source=source):
                meta = dict(source, connectionVersion=4, mapping={"rules": {}})
                origin = {}
                prepare(meta, "Dispatch.csv", rows, origin)
                rule = dict(header=1, columns=["Field", "Field"], native=["Reference", ""])
                meta["mapping"]["rules"][origin["layout"]] = rule
                legacy = {}
                prepare(meta, "Dispatch.csv", rows, legacy)
                self.assertEqual(legacy["header"], 1)
                self.assertEqual(mapped_rows(meta, rows, legacy)[1][0], "Reference")

                meta["connectionVersion"] = 5
                for headings in (None, ["Invoice Number", "Box"]):
                    if headings:
                        rule["headings"] = headings
                    current = {}
                    prepare(meta, "Dispatch.csv", rows, current)
                    self.assertEqual(current["header"], 0)
                    self.assertEqual(mapped_rows(meta, rows, current), rows)
                    fields = [dict(label=name) for name in rows[0]]
                    table = dict(current, inferred=True, columns=2, fields=fields)
                    capture({}, [{"table": table}], rows, meta)
                    self.assertEqual([f["match"] for f in fields], ["Invoice number", "Field"])

    def test_both(self):
        for module, data, number, party in [
            (qbo_files, fixture(), "INV-1042", "Juniper Studio"),
            (xero_files, example(), "INV1", "Maple"),
        ]:
            with self.subTest(module=module.__name__):
                data["files"] += [
                    upload(number + ".pdf", b"%PDF-sample"),
                    upload(
                        "Extra.csv", f"Ticket,Seat\n{number},007\nother,006\n".encode()
                    ),
                    upload("Team.csv", f"Contact,Route\n{party},005\n".encode()),
                    upload("Plan.csv", b"Account name,Budget group\nChecking,001\n"),
                    upload(
                        "Shipping.csv",
                        f"Invoice No,Client,Dispatch\n{number},{party},003\n".encode(),
                    ),
                    upload(
                        "Copy.csv",
                        f"Invoice No,Client,Dispatch\n{number},{party},003\n\n".encode(),
                    ),
                ]
                key, r = module.save(self.db, data)
                self.assertNotIn("blocked", r)

                def idx(name):
                    return next(
                        i for i, v in enumerate(r["reports"]) if v["file"] == name
                    )

                self.assertEqual(r["reconciliation"]["Overlap"], 1)
                self.assertEqual(r["reconciliation"]["Linked"], 4)
                dest = r["outcomes"][str(idx(number + ".pdf"))]["0"]["target"]
                self.assertIn("Invoice", r["targets"][dest])
                extra = idx("Extra.csv")
                corrected, r = revise(
                    self.db,
                    dict(
                        revisionOf=key,
                        report=extra,
                        columns=["Invoice number", "Field"],
                        remember=True,
                    ),
                )
                self.assertNotEqual(corrected, key)
                self.assertEqual(r["reconciliation"]["Linked"], 5)
                self.assertEqual(module.save(self.db, data)[0], corrected)
                f = r["reports"][extra]["table"]["fields"][1]["id"]
                edited, r = revise(
                    self.db,
                    dict(
                        revisionOf=corrected,
                        report=extra,
                        row=2,
                        target=dest,
                        values={f: "008"},
                    ),
                )
                self.assertEqual(r["reconciliation"]["Linked"], 6)
                self.assertNotIn("Unmatched", r["reconciliation"])
                repo = import_review.provider(self.db, edited)
                audit = json.loads("".join(ledger(self.db, edited, repo)))
                self.assertEqual(len(audit["sourceRows"]), r["reconciliation"]["rows"])
                original = next(
                    v
                    for v in audit["sourceRows"]
                    if v["report"] == extra and v["row"] == 3
                )
                self.assertEqual(original["values"][1], "006")
                self.assertEqual(r["changes"][original["id"]]["values"][f], "008")
                buf = io.BytesIO()
                portable.write_zip(self.db, edited, buf)
                with closing(archive.connect(self.root / number)) as db:
                    portable.import_zip(db, buf, edited)
                    import_review.verify_workspace(db, edited, self.root)
                    snapshot = db.execute(
                        "SELECT snapshot FROM workspace_checks WHERE capture=?",
                        (edited,),
                    ).fetchone()[0]
                    controls, _ = archive.read(db, snapshot)
                    roles = controls["xero" if module is xero_files else "qbo"]["roles"]
                    uid = operations.initialize(
                        self.root,
                        "Recovered",
                        preview=True,
                        source=(db, snapshot, roles),
                    )
                    state = operations.snapshot(
                        self.root / (uid + ".sqlite"),
                        controls["from"],
                        controls["through"],
                    )
                    names = [
                        f["name"]
                        for a in state["acts"]
                        for f in a["detail"].get("sourceFiles", [])
                    ]
                    self.assertIn(number + ".pdf", names)
                    entities = (
                        qbo_migration.load
                        if module is qbo_files
                        else xero_migration.translate
                    )(db, edited)[2]
                    doc = next(
                        d
                        for d in entities["Invoice"].values()
                        if d["DocNumber"] == number
                    )
                    self.assertIn(
                        "008",
                        [
                            f["StringValue"]
                            for line in doc["ReportFieldLines"]
                            for f in line["CustomField"]
                        ],
                    )
                    self.assertTrue(
                        any(a.get("CustomField") for a in entities["Account"].values())
                    )
                    self.assertTrue(
                        any(a.get("CustomField") for a in entities["Customer"].values())
                    )
                data["companyId"] = "77777"
                self.assertEqual(
                    module.save(self.db, data)[1]["reconciliation"]["Unmatched"], 2
                )

    def test_product_and_duplicate(self):
        data = fixture()
        data["files"].append(upload("Rates.csv", b"Item,Area\nSurvey,005\n"))
        key, r = qbo_files.save(self.db, data)
        items = qbo_migration.load(self.db, key)[2]["Item"]
        self.assertEqual(
            next(iter(items.values()))["CustomField"][0]["StringValue"], "005"
        )

    def test_known_field(self):
        data = example()
        data["files"].append(
            upload(
                "Contacts.csv", b"ContactName,EmailAddress,Team\nMaple,a@b.test,002\n"
            )
        )
        key, r = xero_files.save(self.db, data)
        idx = next(i for i, v in enumerate(r["reports"]) if v["file"] == "Contacts.csv")
        fields = r["reports"][idx]["table"]["fields"]
        with self.assertRaises(ValueError):
            revise(
                self.db,
                dict(
                    revisionOf=key, report=idx, row=1, values={fields[0]["id"]: "Wrong"}
                ),
            )
        new, _ = revise(
            self.db,
            dict(revisionOf=key, report=idx, row=1, values={fields[2]["id"]: "003"}),
        )
        self.assertEqual(
            next(iter(xero_migration.translate(self.db, new)[2]["Customer"].values()))[
                "CustomField"
            ][0]["StringValue"],
            "003",
        )

    def test_unknown_trial_headings(self):
        import base64

        for module, data in [(qbo_files, fixture()), (xero_files, example())]:
            trial = next(f for f in data["files"] if f["name"] == "Trial Balance.csv")
            raw = base64.b64decode(trial["data"])
            trial.update(
                upload(trial["name"], raw.replace(b"Debit,Credit", b"Left,Right"))
            )
            key, review = module.save(self.db, data)
            idx = next(
                i for i, r in enumerate(review["reports"]) if r["file"] == trial["name"]
            )
            table = review["reports"][idx]["table"]
            self.assertTrue(table["inferred"])
            headings = [
                {"Left": "Debit", "Right": "Credit"}.get(f["label"], "")
                for f in table["fields"]
            ]
            corrected, r = revise(
                self.db,
                dict(
                    revisionOf=key,
                    report=idx,
                    native=headings,
                    columns=["Field"] * len(headings),
                    remember=True,
                ),
            )
            self.assertNotIn("blocked", r)
            self.assertEqual(r["reports"][idx]["kind"], "TrialBalance")
            self.assertEqual(module.save(self.db, data)[0], corrected)
            import_review.verify_workspace(self.db, corrected, self.root)

    def test_exact_overlap_and_conflict(self):
        import base64

        data = example()
        trial = next(f for f in data["files"] if f["name"] == "Trial Balance.csv")
        raw = base64.b64decode(trial["data"])
        data["files"].append(
            upload("Trial Balance copy.csv", raw.replace(b"\n", b"\r\n"))
        )
        key, r = xero_files.save(self.db, data)
        self.assertEqual(r["reconciliation"]["repeatedTables"], 1)
        import_review.verify_workspace(self.db, key, self.root)
        data["files"][-1] = upload("Trial Balance copy.csv", raw + b"\n")
        with self.assertRaisesRegex(ValueError, "Duplicate Xero report"):
            xero_files.save(self.db, data)

    def test_xero_items(self):
        data = example()
        data["files"].append(
            upload(
                "Items.csv",
                b"ItemCode,ItemName,SalesUnitPrice,SalesAccount,Colour\n001,Service,25,400,blue\n",
            )
        )
        data["files"].append(upload("Options.csv", b"SKU,Location ref\n001,003\n"))
        key, r = xero_files.save(self.db, data)
        self.assertNotIn("blocked", r)
        items = xero_migration.translate(self.db, key)[2]["Item"]
        self.assertEqual(
            [f["StringValue"] for f in next(iter(items.values()))["CustomField"]],
            ["blue", "003"],
        )
        import_review.verify_workspace(self.db, key, self.root)

    def test_reuse_exact_row_and_filter(self):
        from preservation.report_fields import inspect

        data = example()
        data["files"].append(upload("Area.csv", b"Place,Area\nAlpha,003\nBeta,004\n"))
        key, r = xero_files.save(self.db, data)
        idx = next(
            i for i, item in enumerate(r["reports"]) if item["file"] == "Area.csv"
        )
        dest = next(k for k, v in r["targets"].items() if v.startswith("Invoice"))
        new, r = revise(
            self.db, dict(revisionOf=key, report=idx, row=1, target=dest, remember=True)
        )
        view = inspect(
            self.db, new, import_review.provider(self.db, new), idx, unmatched=True
        )
        self.assertEqual([v["row"] for v in view["records"]], [3])
        data["files"][-1] = upload("Area.csv", b"Place,Area\nAlpha,004\nAlpha,003\n")
        _, second = xero_files.save(self.db, data)
        self.assertEqual(second["outcomes"][str(idx)]["2"]["target"], dest)
        self.assertEqual(second["outcomes"][str(idx)]["1"]["status"], "Unmatched")
