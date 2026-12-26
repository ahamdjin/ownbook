"""Imports that must never post on their own."""

import io
import json
import tempfile
import unittest
import zipfile
from pathlib import Path
from unittest.mock import patch

from tests.test_qbo_backup import END, ENV, FILE, START, Source, api, b, crm, server


class Orders(Source):
    def __init__(self):
        super().__init__()
        self.rows["Class"] = [
            dict(
                Id="7", Name="Installation", FullyQualifiedName="Projects:Installation"
            )
        ]
        self.rows["Item"][0]["ExpenseAccountRef"] = dict(value="5")

        def estimate(uid, **kw):
            return dict(
                Id=uid,
                DocNumber="E-" + uid,
                TxnDate="2026-02-01",
                TxnStatus="Accepted",
                TotalAmt=4500,
                CustomerRef=dict(value="A"),
                Line=[
                    dict(
                        Amount=4500,
                        DetailType="SalesItemLineDetail",
                        SalesItemLineDetail=dict(
                            Qty=3,
                            UnitPrice=1500,
                            ClassRef=dict(value="7"),
                            ItemRef=dict(value="42"),
                        ),
                    )
                ],
                **kw,
            )

        self.rows["Estimate"] = [
            estimate("10"),
            estimate("21", LinkedTxn=[dict(TxnId="10", TxnType="Invoice")]),
            estimate("22", CurrencyRef=dict(value="CAD")),
        ]

        def order(uid):
            return dict(
                Id=uid,
                DocNumber="PO-" + uid,
                TxnDate="2026-02-01",
                POStatus="Open",
                TotalAmt=25,
                VendorRef=dict(value="V"),
                Line=[
                    dict(
                        Amount=25,
                        DetailType="ItemBasedExpenseLineDetail",
                        ItemBasedExpenseLineDetail=dict(
                            ItemRef=dict(value="42"), Qty=1, UnitPrice=25
                        ),
                    )
                ],
            )

        self.rows["PurchaseOrder"] = [order("10"), order("23"), order("24")]
        self.rows["PurchaseOrder"][2].pop("POStatus")
        self.rows["Bill"][0]["Line"] = [
            dict(LinkedTxn=[dict(TxnId="23", TxnType="PurchaseOrder")])
        ]


class Forms(unittest.TestCase):
    def test_reopen_and_convert(self):
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.enterContext(patch.dict("os.environ", ENV))
        self.enterContext(patch.object(b, "connection", return_value=Orders()))
        self.enterContext(patch.object(b, "signed_file", return_value=FILE))
        self.enterContext(patch.object(crm, "KEY", root / "unused"))
        books = root / "books"
        with server.serve(books) as port:
            setup = api.issue(books, "setup", "provision")

            def call(route, body=None):
                return server.http(port, setup, "/imports/" + route, body)

            key = call("backup", {"from": START, "through": END})["id"]
            report = call("verify/" + key, {})
            expected = dict(total=3, linked=1, eligible=1)
            self.assertEqual(
                report["forms"], {"Estimate": expected, "PurchaseOrder": expected}
            )
            catalog = call("catalog")[0]
            self.assertEqual(report["forms"], catalog["forms"])
            with zipfile.ZipFile(io.BytesIO(call("download/" + key))) as z:
                self.assertEqual(
                    json.loads(z.read("receipt.json"))["workspaceVerification"][
                        "forms"
                    ],
                    report["forms"],
                )
            uid = server.http(
                port, setup, "/books", dict(name="Orders", source=catalog["source"])
            )["id"]
        auth = api.issue(books, uid, "write")
        base = "/books/" + uid
        with server.serve(books) as port:

            def work(route="", body=None, status=None):
                return server.http(port, auth, base + route, body, status)

            initial = work()
            forms = work("/source-forms")["data"]
            self.assertEqual(forms, initial["sourceForms"])
            self.assertEqual(forms[0]["categories"][0]["name"], "Projects:Installation")
            self.assertTrue(
                all(len(r["files"]) == 1 and r["files"][0]["rendered"] for r in forms)
            )
            self.assertEqual(work("/check")["entries"], 5)
            acts = {x["num"]: x["id"] for x in initial["acts"]}
            self.assertEqual(forms[1]["links"][0]["activity"], acts["10"])
            self.assertEqual(forms[4]["links"][0]["activity"], acts["13"])
            for form in forms:
                payload = dict(
                    version=0,
                    request="origin-" + str(form["id"]),
                    fromSourceForm=form["id"],
                )
                if form.get("reason"):
                    work("/drafts", payload, 400)
            self.assertEqual(
                initial["company"]["version"], work()["company"]["version"]
            )
            for i, form in enumerate([forms[0], forms[3]]):
                version = work()["company"]["version"]
                payload = dict(
                    version=version,
                    request="draft-" + str(i),
                    fromSourceForm=form["id"],
                )
                draft = work("/drafts", payload)["id"]
                self.assertEqual(draft, work("/drafts", payload)["id"])
                state = work()
                self.assertEqual(len(state["acts"]), 5 + i)
                self.assertEqual(
                    next(
                        r["draft"]
                        for r in state["sourceForms"]
                        if r["id"] == form["id"]
                    ),
                    draft,
                )
                work(
                    "/drafts",
                    dict(payload, version=version + 1, request="retry" + str(i)),
                    400,
                )
                data = state["drafts"][0]["payload"]
                self.assertEqual(data["kind"], form["target"])
                work(
                    "/drafts",
                    dict(
                        data,
                        draft=draft,
                        contact=999,
                        version=version + 1,
                        request="wrong-party" + str(i),
                    ),
                    400,
                )
                work(
                    "/drafts",
                    dict(
                        data,
                        draft=draft,
                        frequency="Monthly",
                        version=version + 1,
                        request="repeat" + str(i),
                    ),
                    400,
                )
                self.assertEqual(work("/check")["entries"], 5 + i)
                updated = work(
                    "/drafts",
                    dict(
                        data, draft=draft, version=version + 1, request="save" + str(i)
                    ),
                )["id"]
                route = "/invoices" if not i else "/bills"
                posted = work(
                    route,
                    dict(
                        data,
                        draft=updated,
                        version=version + 2,
                        request="post" + str(i),
                    ),
                )["id"]
                current = work("/source-forms/" + str(form["id"]))["data"]
                self.assertEqual(current["activity"], posted)
                self.assertIsNone(current["draft"])
                work(
                    "/drafts",
                    dict(payload, version=version + 3, request="another" + str(i)),
                    400,
                )
                self.assertEqual(work("/check")["entries"], 6 + i)
