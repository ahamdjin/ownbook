import tempfile
import unittest
import uuid
from datetime import date, timedelta
from pathlib import Path
from unittest.mock import patch

import archive
import book
import crm
from tests.sample_book import initialize_sample
import operations as o
from tests import test_qbo as qb


class BookFields(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.file = self.root / (initialize_sample(self.root, "Sample") + ".sqlite")
        self.today = date.today().isoformat()
        b = self.view()
        self.ids = {a["name"]: a["id"] for a in b["accounts"]}
        self.buyer = next(p["id"] for p in b["contacts"] if p["kind"] == "Customer")
        self.vendor = next(p["id"] for p in b["contacts"] if p["kind"] == "Vendor")

    def view(self):
        return o.snapshot(self.file)

    def save(self, op, **p):
        return o.mutate(
            self.file,
            dict(
                p,
                op=op,
                request=uuid.uuid4().hex,
                version=self.view()["company"]["version"],
            ),
        )

    def field(self, **kwargs):
        return self.save(
            "customField",
            field=dict(
                {"label": "Project", "type": "Text", "kinds": ["Invoice"]}, **kwargs
            ),
        )

    def doc(self, **kwargs):
        return dict(
            {
                "kind": "Invoice",
                "contact": self.buyer,
                "day": self.today,
                "due": self.today,
                "invoice": {"terms": "0"},
                "items": [
                    dict(qty="1", rate="10", account=self.ids["Service revenue"])
                ],
            },
            **kwargs,
        )

    def record(self, key):
        return next(a for a in self.view()["acts"] if a["id"] == key)

    def test_fields_in_draft_edit_and_history(self):
        base = self.view()["reports"]
        f = self.field(required=True, print=True)
        private = self.field(label="Internal")
        self.assertEqual(self.view()["reports"], base)
        d = self.save("draft", **self.doc())
        with self.assertRaisesRegex(ValueError, "Project is required"):
            self.save("post", draft=d, **self.doc())
        self.assertEqual(len(self.view()["drafts"]), 1)
        original = self.save(
            "post", draft=d, **self.doc(custom={f: "East", private: "Never print"})
        )
        self.field(id=f, label="Territory", print=False)
        edited = self.save("editDocument", id=original, **self.doc(custom={f: "West"}))
        old = self.record(original)["detail"]["custom"]
        self.assertTrue(old[f]["print"])
        self.assertFalse(old[private]["print"])
        self.assertEqual(old[f]["label"], "Project")
        self.assertEqual(
            self.record(edited)["detail"]["custom"][f],
            {"label": "Territory", "value": "West", "print": False},
        )
        self.assertEqual(
            self.record(self.record(original)["offset"])["detail"]["custom"], old
        )
        self.assertEqual(
            self.view()["reports"]["pl"]["Income"], base["pl"]["Income"] + 1000
        )
        self.assertFalse(self.view()["drafts"])
        o.check(self.file)

    def test_types_scope_archiving_and_book_isolation(self):
        for typ, valid, invalid in [
            ("Number", "0.0", "nan"),
            ("Date", "2024-02-29", "2023-02-29"),
            ("Dropdown", "East", "Other"),
            ("Yes / No", "No", "0"),
        ]:
            key = self.field(label=typ, type=typ, options=["East", "West"])
            with self.assertRaises(ValueError):
                self.save("post", **self.doc(custom={key: invalid}))
            self.save("post", **self.doc(custom={key: valid}))
        with self.assertRaises(ValueError):
            self.field(label=" number ")
        with self.assertRaises(ValueError):
            self.save("draft", kind="Bill", custom={key: "Yes"})
        self.field(label=typ, type=typ, id=key, active=False)
        with self.assertRaises(ValueError):
            self.save("draft", kind="Invoice", custom={key: "Yes"})
        self.file = self.root / (o.initialize(self.root, "Other") + ".sqlite")
        self.assertEqual(self.view()["customFields"], [])
        with self.assertRaises(ValueError):
            self.save("draft", kind="Invoice", custom={key: "Yes"})

    def test_all_forms_and_account(self):
        field = self.field(kinds=list(o.PREFIX) + ["Account"])
        vals = {field: "Test"}
        bank = self.ids["Checking"]
        ids = []
        for kind in o.PREFIX:
            sales = kind in ("Sale", "Invoice", "Receipt")
            acc = self.ids["Service revenue" if sales else "Supplies"]
            data = dict(kind=kind, day=self.today, custom=vals)
            if kind == "Journal":
                data["lines"] = [
                    dict(account=bank, debit="10"),
                    dict(account=acc, credit="10"),
                ]
            else:
                data.update(
                    bank=bank,
                    contact=self.buyer if sales else self.vendor,
                    due=self.today,
                    amount="10",
                    items=[dict(account=acc, amount="10")],
                )
            ids.append(self.save("post", **data))
        for i in ids:
            self.assertEqual(self.record(i)["detail"]["custom"][field]["value"], "Test")
        self.save("account", id=bank, name="Cash", role="BANK", custom=vals)
        account = next(r for r in self.view()["reports"]["trial"] if r["id"] == bank)
        self.assertEqual(account["custom"][field]["value"], "Test")
        o.check(self.file)

    def test_recurring_fields_can_be_revised_without_rewriting_history(self):
        f = self.field()
        day = str(date.today() - timedelta(days=7))
        first = self.save(
            "post", **self.doc(day=day, due=day, frequency="Weekly", custom={f: "A"})
        )
        schedule, = [s for s in self.view()["schedules"] if s["frequency"] == "Weekly"]
        self.assertEqual(schedule["payload"]["custom"][f], "A")
        self.save("schedule", id=schedule["id"], day=self.today, custom={f: "B"})
        next_id = self.save("run", id=schedule["id"])
        self.assertEqual(self.record(first)["detail"]["custom"][f]["value"], "A")
        self.assertEqual(self.record(next_id)["detail"]["custom"][f]["value"], "B")
        o.check(self.file)

    def test_capture_preserves_scoped_values(self):
        rows, reports = qb.fixture()
        for kind, val in [
            ("Invoice", "00043"),
            ("Bill", "Vendor PO"),
            ("Customer", "North"),
            ("Account", "A-1"),
            ("Payment", "Receipt"),
        ]:
            rows[kind][0]["CustomField"] = [
                dict(
                    DefinitionId="1",
                    Name="Reference",
                    Type="StringType",
                    StringValue=val,
                )
            ]
        rows["Invoice"][1]["CustomField"] = [
            dict(DefinitionId="1", StringValue="B"),
            dict(DefinitionId="2", Name="Flag", BooleanValue=False),
            dict(DefinitionId="3", Name="Count", NumberValue=0),
        ]
        src = self.root / "source.sqlite"
        db = archive.connect(src)
        capture = self.root / "capture"
        capture.mkdir()
        qb.capture(capture, rows, reports, self.root / "dummy")
        key = qb.c.store(db, qb.c.QBO, capture)
        qb.q.migrate(db, key, self.root / "converted.sqlite")
        snap = db.execute("SELECT id FROM sources").fetchone()[0]
        controls, _ = archive.read(db, snap)
        db.close()
        before = src.read_bytes()
        with book.readonly(src) as db:
            self.file = self.root / (
                o.initialize(
                    self.root, "Converted", source=(db, snap, controls["qbo"]["roles"])
                )
                + ".sqlite"
            )
        b = self.view()
        acts = {r["num"]: r["detail"] for r in b["acts"]}
        first = next(iter(acts["10"]["custom"]))
        self.assertEqual(acts["10"]["custom"][first]["value"], "00043")
        self.assertEqual(acts["11"]["custom"][first]["value"], "B")
        self.assertEqual(
            {i["value"] for i in acts["11"]["custom"].values()}, {"B", "false", "0"}
        )
        self.assertNotIn(first, acts["13"]["custom"])
        self.assertEqual(
            next(iter(acts["10"]["partyFields"].values()))["value"], "North"
        )
        self.assertEqual(next(iter(acts["12"]["custom"].values()))["value"], "Receipt")
        self.assertTrue(any(a.get("custom") for a in b["accounts"]))
        self.assertFalse(any(f["print"] for f in b["customFields"]))
        self.assertEqual(len(b["customFields"]), 7)
        self.assertEqual(src.read_bytes(), before)
        o.check(self.file)

    def test_twenty_reads_only_mapped_fields(self):
        uid = str(uuid.uuid4())
        with (
            patch(
                "crm.field_catalog",
                return_value=[
                    dict(id="one", object="people", name="area"),
                    dict(id="two", object="people", name="privateNotes"),
                ],
            ),
            patch(
                "crm.read_local",
                return_value={
                    "people": {"edges": [{"node": {"id": uid, "f0": "East"}}]}
                },
            ) as read,
        ):
            result = crm.field_values(
                "people", uid, [dict(id="field", sourceId="one", active=True)]
            )
            self.assertEqual(result, {"field": "East"})
            self.assertNotIn("privateNotes", read.call_args.args[1]["query"])
