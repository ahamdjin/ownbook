import tempfile
import unittest
import uuid
from pathlib import Path
from unittest.mock import patch

import crm
import operations as o
from sqlalchemy.exc import IntegrityError


class TwentyBridge(unittest.TestCase):
    def test_simultaneous_dashboard_reads_are_shared_only_within_one_refresh(self):
        from concurrent.futures import ThreadPoolExecutor

        first, second = crm.DirectoryReads(), crm.DirectoryReads()
        with (
            patch("crm.time.monotonic", return_value=10) as clock,
            patch("crm.directory", side_effect=[{"a": 1}, {"b": 2}, ValueError("offline"), {}]) as read,
            ThreadPoolExecutor(max_workers=8) as pool,
        ):
            self.assertEqual(list(pool.map(lambda _: first.read(), range(8))), [{"a": 1}] * 8)
            self.assertEqual(read.call_count, 1)
            self.assertEqual(second.read(), {"b": 2})
            clock.return_value = 10.9
            self.assertEqual(first.read(), {"a": 1})
            clock.return_value = 11
            with self.assertRaisesRegex(ValueError, "offline"):
                first.read()
            self.assertEqual(first.read(), {})
            self.assertEqual(first.read(), {})
            self.assertEqual(read.call_count, 4)

    def test_lookups_stay_local(self):
        with patch("crm.http.client.HTTPConnection") as connect:
            with self.assertRaises(ValueError):
                crm.lookup("tasks")
            connect.assert_not_called()
            with patch("crm.KEY") as key:
                key.read_text.return_value = "dummy"
                response = connect.return_value.getresponse.return_value
                response.status = 200
                response.read.return_value = (
                    b'{"data":{"people":{"edges":[],"pageInfo":{"hasNextPage":false}}}}'
                )
                self.assertEqual(crm.lookup("people"), {"rows": [], "next": None})
                connect.assert_called_once_with("127.0.0.1", 8325, timeout=6)
                response.status = 302
                with self.assertRaisesRegex(ValueError, "Could not read OwnBook"):
                    crm.lookup("companies")

    def test_workspace_pagination_fails_closed_and_retry_starts_fresh(self):
        import ledger_views

        def page(key, cursor, more=True):
            return dict(edges=[dict(node=dict(id=key, name=key))],
                        pageInfo=dict(hasNextPage=more, endCursor=cursor))

        for owner, method, collection, read in (
            (crm, "read_local", "opportunities", lambda: [r["uid"] for r in crm.deals()]),
            (ledger_views, "request", "transactions", lambda: list(ledger_views.existing("transactions"))),
        ):
            first, second = page("first", "a"), page("second", "b")
            for invalid in (page("third", "a"), page("third", None), page("third", "c", "false"),
                            dict(edges=[], pageInfo={"hasNextPage": True, "endCursor": "c"})):
                with self.subTest(collection=collection, invalid=invalid):
                    pages = [first, second, invalid, first, page("next", None, False)]
                    with patch.object(owner, method, side_effect=[{collection: p} for p in pages]) as query:
                        with self.assertRaisesRegex(ValueError, "workspace page|pagination"):
                            read()
                        self.assertEqual(query.call_count, 3)
                        self.assertEqual(read(), ["first", "next"])
                        self.assertIsNone(query.call_args_list[3].args[-1]["variables"]["after"])

    def test_money_requires_exact_positive_usd(self):
        for code, micros, expected in [
            ("USD", "5000000", "5.00"),
            ("EUR", 1000000, None),
            ("USD", 1234567, None),
            ("USD", 0, None),
            ("USD", -1000000, None),
            ("USD", None, None),
        ]:
            row = crm.simplify(
                "opportunities",
                dict(
                    id="1",
                    name="Test",
                    amount=dict(currencyCode=code, amountMicros=micros),
                ),
            )
            self.assertEqual(row["amount"], expected)

    def test_link_is_per_book_and_atomic(self):
        with tempfile.TemporaryDirectory() as folder:
            folder = Path(folder)
            path = folder / (o.initialize(folder, "Local test") + ".sqlite")
            uid = str(uuid.uuid4())

            def save(name):
                o.mutate(
                    path,
                    dict(
                        op="contact",
                        kind="Customer",
                        name=name,
                        request=str(uuid.uuid4()),
                        crm_source="companies",
                        crm_id=uid,
                        version=o.snapshot(path)["company"]["version"],
                    ),
                )

            save("New account")
            with self.assertRaises(IntegrityError):
                save("Duplicate under another name")
            book = o.snapshot(path)
            self.assertEqual([row["crm_id"] for row in book["contacts"]], [uid])
            self.assertEqual(book["acts"], [])


class SharedDirectory(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        root = Path(folder.name)
        self.path = root / (o.initialize(root, "Sandbox") + ".sqlite")
        self.party = dict(source="people", uid=str(uuid.uuid4()), name="Example Person")
        self.row = "crm:people:" + self.party["uid"]

    def save(self, **data):
        data.update(request=uuid.uuid4().hex, version=self.view()["company"]["version"])
        return o.mutate(self.path, data, party=self.party)

    def view(self):
        return o.snapshot(self.path)

    def document(self, kind="Invoice", amount="13.99"):
        book = self.view()
        accounts = {a["name"]: a["id"] for a in book["accounts"]}
        return self.save(
            op="post", kind=kind, day=book["today"], due=book["today"],
            contact=self.row,
            items=[dict(account=accounts["Service revenue" if kind == "Invoice" else "Supplies"],
                        amount=amount)],
        )

    def test_one_identity_two_roles_with_stable_relations(self):
        import ledger_views
        self.document()
        self.document()
        self.document("Bill")
        b = self.view()
        self.assertEqual(sorted(c["kind"] for c in b["contacts"]), ["Customer", "Vendor"])
        self.assertEqual({c["crm_id"] for c in b["contacts"]}, {self.party["uid"]})
        data = ledger_views.project(self.path.stem, b)
        entries = data["transactions"]
        self.assertEqual(len(entries), 3)
        self.assertTrue(all(e["personId"] == self.party["uid"] and not e["companyId"] for e in entries))
        for entry in entries:
            expected = ledger_views.money(-1399 if entry["entryKind"] == "Bill" else 1399)
            self.assertEqual(entry["amount"], expected)
            self.assertEqual(entry["balance"], expected)
        self.assertTrue(all(a["total"] == 1399 for a in b["acts"]))
        self.assertEqual(entries, ledger_views.project(self.path.stem, self.view())["transactions"])
        self.assertNotEqual(entries[0]["id"], ledger_views.project("another", b)["transactions"][0]["id"])
        with patch.object(crm, "directory", return_value={self.row[4:]: self.party}), patch.object(
            ledger_views, "existing", side_effect=lambda k: {r["id"]:r for r in data[k]}
        ), patch.object(ledger_views, "request") as send:
            self.assertEqual(ledger_views.sync(self.path), 0)
            send.assert_not_called()

    def test_refresh_projects_current_linked_names_without_rewriting_book(self):
        import ledger_views as views

        self.document()
        self.document("Bill")
        original = self.view()
        existing = views.project(self.path.stem, original)
        current = {self.row[4:]: dict(self.party, name="Current name")}
        with (
            patch.object(crm, "directory", return_value=current) as directory,
            patch.object(views, "existing", side_effect=lambda k: {r["id"]: r for r in existing[k]}),
            patch.object(views, "request") as send,
        ):
            self.assertEqual(views.sync(self.path), 2)
            directory.assert_called_once()
            for entry in existing["transactions"]:
                send.assert_any_call("PATCH", "rest/transactions/" + entry["id"],
                                     {"transactionTitle": "Current name"})
        self.assertEqual(self.view()["contacts"], original["contacts"])

    def test_failure_rolls_back_new_role(self):
        with self.assertRaises(ValueError):
            self.document(amount="-15")
        self.assertEqual(self.view()["contacts"], [])
        self.assertEqual(self.view()["acts"], [])
        self.assertEqual(self.view()["company"]["version"], 0)

    def test_import_link_is_explicit_and_preserves_history(self):
        import ledger_views
        local = self.save(op="contact", kind="Customer", name="Old name")
        self.party["source"] = "companies"
        self.row = "crm:companies:" + self.party["uid"]
        self.save(op="linkParty", id=local, contact=self.row)
        self.document()
        with self.assertRaises(ValueError):
            self.save(op="linkParty", id=local, contact=self.row)
        b = self.view()
        self.assertEqual(len(b["contacts"]), 1)
        self.assertEqual(b["contacts"][0]["name"], "Old name")
        self.assertEqual(b["acts"][0]["contact"], local)
        self.assertEqual(ledger_views.project("book", b)["transactions"][0]["companyId"], self.party["uid"])
        crm.attach_directory(b, {self.row[4:]: dict(self.party, name="Current name")})
        self.assertEqual(b["acts"][0]["party"], "Current name")
        self.assertEqual(self.view()["contacts"][0]["name"], "Old name")

    def test_mismatched_or_missing_directory_id(self):
        with self.assertRaises(ValueError):
            self.save(op="job", contact="crm:companies:" + self.party["uid"], name="Example")
        with self.assertRaises(ValueError):
            self.save(op="linkParty", contact=1, id=1)
        self.assertEqual(self.view()["contacts"], [])

    def test_directory_paginates_and_preserves_namesakes(self):
        rows = [dict(self.party, uid=str(uuid.uuid4())) for _ in range(2)]
        with patch.object(crm, "lookup", side_effect=[
            {"rows":[],"next":None}, {"rows":rows[:1],"next":"second"},
            {"rows":rows[1:],"next":None},
        ]) as lookup:
            self.assertEqual(len(crm.directory()), 2)
            lookup.assert_called_with("people", "second")


class NativeAccountingTables(unittest.TestCase):
    def test_native_direction_applies_once_and_preserves_subcent_precision(self):
        from twenty.records import signed_amount, source_money
        for kind in ("Bill", "Payment", "Expense", "CreditMemo", "PurchaseOrder"):
            for value in (750, -750):
                self.assertEqual(signed_amount(kind, value), -750)
            self.assertEqual(signed_amount(kind, 0), 0)
        for kind in ("Receipt", "Sale", "Invoice", "Estimate", "VendorCredit", "Journal"):
            for value in (750, -750, 0):
                self.assertEqual(signed_amount(kind, value), value)
        self.assertEqual(source_money("1.234567", "EUR", "PurchaseOrder"),
                         {"currencyCode": "EUR", "amountMicros": "-1234567"})

    def test_schedule_amount_counts_one_side_and_rounds_tax_once(self):
        journal = dict(kind="Journal", lines=[dict(debit="2.25"), dict(debit="1.75"), dict(credit="4")])
        self.assertEqual(o.schedule_total(journal), 400)
        expense = dict(kind="Expense", taxRate="10", items=[dict(amount="0.03"), dict(amount="0.02")])
        self.assertEqual(o.schedule_total(expense), 6)

    def test_offline_schedule_without_amount_keeps_its_original_fields(self):
        import ledger_views as l
        old = dict(id="1", name="Rent")
        with patch.object(l, "snapshot", return_value={}), patch.object(
            l, "project", return_value={"ledgerSchedules": [{**old, "amount": l.money(123)}]}
        ), patch.object(l, "request") as send, patch.object(l, "existing", side_effect=[
            ValueError('Cannot query field "amount" on type "LedgerSchedule"'), {"1":old}
        ]) as read:
            self.assertEqual(l.sync(Path("sample.sqlite")), 0)
            read.assert_called_with("ledgerSchedules", legacy_schedule=True)
            send.assert_not_called()

    def test_large_import_and_two_tab_opens_share_native_request_budget(self):
        import ledger_views as views
        import re

        # One book, one API key. Creation and both opens can land in the
        # same minute. Leave room for the directory and dashboard queries.
        records = {
            kind: [{"id": str(i), "name": str(i)} for i in range(count)]
            for kind, count in (
                ("transactions", 1801), ("ledgerAccounts", 7),
                ("ledgerBankLines", 721), ("ledgerReconciliationLines", 721),
                ("ledgerReports", 6), ("ledgerImportRecords", 55),
            )
        }
        native = {kind: [] for kind in records}

        def respond(method, endpoint, payload):
            self.assertEqual(method, "POST")
            if endpoint == "graphql":
                kind, size = re.search(r"(\w+)\(first:(\d+)", payload["query"]).groups()
                self.assertLessEqual(int(size), 200)
                start = int(payload["variables"]["after"] or 0)
                end = start + int(size)
                return {kind: {
                    "edges": [{"node": row.copy()} for row in native[kind][start:end]],
                    "pageInfo": {"endCursor": str(end), "hasNextPage": end < len(native[kind])},
                }}
            kind = endpoint.split("?")[0].split("/")[-1]
            if isinstance(payload, dict):
                native[kind].append(payload)
                return {}
            self.assertLessEqual(len(payload), 100)
            native[kind].extend(payload)
            return {"create" + kind[0].upper() + kind[1:]: payload}

        with (
            patch.object(views, "snapshot", return_value={}),
            patch.object(views, "transaction_collection", return_value="transactions"),
            patch.object(views, "project", return_value=records),
            patch.object(views, "request", side_effect=respond) as send,
        ):
            path = Path("sample.sqlite")
            self.assertEqual(views.sync(path), sum(map(len, records.values())))
            self.assertEqual(views.sync(path), 0)
            self.assertEqual(views.sync(path), 0)
            self.assertEqual(native, records)
            self.assertLessEqual(send.call_count, 90)

    def test_native_retry_rereads_after_lost_reply_and_preserves_other_rows(self):
        import ledger_views as views

        entries = [{"id": str(i), "name": str(i)} for i in range(views.CREATE_BATCH_SIZE + 2)]
        native = {"crm": {"id": "crm", "name": "Independent"}}
        batches = []

        def create(method, route, rows):
            self.assertEqual((method, route), ("POST", "rest/batch/transactions?fields=id"))
            batches.append(len(rows))
            for row in rows:
                self.assertNotIn(row["id"], native)
                native[row["id"]] = row
            if len(batches) == 2:
                raise views.NativeTransportError("reply lost")
            return {"createTransactions": rows}

        with (
            patch.object(views, "snapshot", return_value={}) as snapshot,
            patch.object(views, "project", return_value={"transactions": entries}),
            patch.object(views, "existing", side_effect=lambda kind: native.copy()) as read,
            patch.object(views, "request", side_effect=create),
        ):
            # Only the first batch was acknowledged. Both are present on re-read.
            self.assertEqual(views.sync(Path("sample.sqlite")), views.CREATE_BATCH_SIZE)
            self.assertEqual(read.call_count, 2)
            snapshot.assert_called_once()
            self.assertEqual(views.sync(Path("sample.sqlite")), 0)
        self.assertEqual(batches, [views.CREATE_BATCH_SIZE, 2])
        self.assertEqual(len(native), len(entries) + 1)
        self.assertEqual(native["crm"]["name"], "Independent")

    def test_interrupted_legacy_publish_retries_once_without_mutating_source(self):
        import ledger_views as views

        row = {"id": "1", "name": "Rent", "amount": views.money(123)}
        unsupported = ValueError('Cannot query field "amount" on type "LedgerSchedule"')
        with (
            patch.object(views, "snapshot", return_value={}),
            patch.object(views, "project", return_value={"ledgerSchedules": [row]}),
            patch.object(views, "existing", side_effect=[unsupported, {}, unsupported, {}]),
            patch.object(views, "request", side_effect=[views.NativeTransportError(), {}]) as send,
        ):
            self.assertEqual(views.sync(Path("sample.sqlite")), 1)
            self.assertEqual(send.call_args_list[0], send.call_args_list[1])
            self.assertEqual(send.call_args.args[2], {"id": "1", "name": "Rent"})
            self.assertEqual(row["amount"], views.money(123))

    def test_only_interrupted_transport_retries_and_budget_is_per_publication(self):
        import ledger_views as views

        records = {"transactions": [{"id": "1"}], "ledgerAccounts": [{"id": "2"}]}
        with (
            patch.object(views, "snapshot", return_value={}),
            patch.object(views, "project", return_value=records),
            patch.object(views, "existing", return_value={}),
            patch.object(views, "request") as send,
        ):
            for error in (PermissionError(), ValueError("invalid response")):
                send.reset_mock()
                send.side_effect = error
                with self.assertRaises(type(error)):
                    views.sync(Path("sample.sqlite"))
                send.assert_called_once()
            send.reset_mock()
            send.side_effect = [views.NativeTransportError(), {}, views.NativeTransportError()]
            with self.assertRaises(views.NativeTransportError):
                views.sync(Path("sample.sqlite"))
            self.assertEqual(send.call_count, 3)

    def test_native_transport_classification_keeps_credential_errors_separate(self):
        import ledger_views as views

        with (
            patch.object(Path, "read_text", return_value="test") as token,
            patch("ledger_views.http.client.HTTPConnection") as connection,
        ):
            connection.return_value.getresponse.side_effect = ConnectionResetError()
            with self.assertRaises(views.NativeTransportError):
                views.request("POST", "rest/transactions", {"id": "1"})
            connection.return_value.close.assert_called_once()
            token.side_effect = PermissionError()
            with self.assertRaises(PermissionError):
                views.request("POST", "rest/transactions", {"id": "1"})
            connection.assert_called_once()

    def test_column_presets_keep_custom_views_and_resume_upgrades(self):
        from twenty.column_defaults import PRESETS, _factory, changes
        for slug in PRESETS:
            for original in _factory(slug):
                target = changes(slug, original)
                self.assertTrue(target, slug)
                self.assertEqual(changes(slug, {**original, **target}), {}, slug)
                first = next(iter(target))
                self.assertEqual(changes(slug, {**original, first:(0, 555, True)}), {}, slug)
                half = {**original, first:target[first]}
                self.assertEqual(changes(slug, half), {k:v for k,v in target.items() if k!=first})

    def test_cash_view_status_only_installed_once_on_untouched_views(self):
        from twenty.column_defaults import PRESETS, _factory, changes, apply_columns

        def install(columns, filters):
            writes = []
            fields = [dict(id="view-" + key, fieldMetadataId=key, position=i,
                           size=size, isVisible=visible)
                      for key, (i, size, visible) in columns.items()]
            view = dict(id="stock", objectMetadataId="txn", viewFields=fields,
                        viewFilters=[dict(fieldMetadataId=k, operand=op, value=v)
                                     for k, op, v in filters])
            keys = set(columns) | {"paymentState", "entryKind"}
            obj = dict(id="txn", fieldsList=[dict(id=k, name=k) for k in keys])

            def meta(query, **variables):
                if not variables:
                    return dict(objects=dict(edges=[dict(node=obj)]), getViews=[view])
                writes.append(variables["input"])

            apply_columns(meta, {slug: ("txn", "stock")})
            return writes

        for slug, kind in (("payments-received", "Receipt"), ("bill-payments", "Payment"),
                           ("sales-receipts", "Sale"), ("expenses", "Expense")):
            with self.subTest(slug=slug):
                original = next(_factory(slug))
                stock = {**original, **changes(slug, original)}
                filters = [("entryKind", "IS", kind)]
                width = PRESETS[slug]["paymentState"]
                addition = dict(viewId="stock", fieldMetadataId="paymentState",
                                position=len(stock), size=width, isVisible=True)
                self.assertEqual(install(stock, filters), [addition])
                self.assertEqual(install(original, filters)[-1], addition)
                for visible in (True, False):
                    saved = {**stock, "paymentState": (len(stock), width, visible)}
                    self.assertEqual(install(saved, filters), [])
                for custom in (dict(memo=(2, 329, True)), dict(extra=(7, 128, True)),
                               dict(amount=(1, 148, True), entryDay=(3, 126, True))):
                    self.assertEqual(install({**stock, **custom}, filters), [])
                for custom in ([], [("entryKind", "IS", "Journal")],
                               filters + [("memo", "CONTAINS", "fee")]):
                    self.assertEqual(install(stock, custom), [])
                    self.assertEqual(install(original, custom), [])

    def test_native_refresh_clears_stale_currency_parts_only(self):
        from ledger_views import CURRENCY_FIELDS, money, update_fields

        for field in CURRENCY_FIELDS:
            with self.subTest(field=field):
                old = {field: money(201), "name": "Credit", "personId": "previous"}
                cleared = {field: None, "name": "Credit", "personId": None}
                self.assertEqual(update_fields(old, cleared), {
                    field: {"amountMicros": None, "currencyCode": None}, "personId": None,
                })
                self.assertEqual(update_fields(cleared, cleared), {})
                self.assertEqual(update_fields(old, {field: money(0)}), {field: money(0)})
                self.assertEqual(update_fields(old, {"name": "Credit"}), {})

    def test_cash_columns_use_bank_postings_and_keep_blank_sides_null(self):
        from ledger_views import money, transaction_columns

        def columns(*values, **changes):
            row = dict(day="2026-12-01", kind="Journal", party=" Merchant ",
                       detail={"description": "Opening capital"},
                       lines=[dict(account=i, value=v) for i,v in enumerate(values)])
            return transaction_columns({**row, **changes}, {0, 1}, "2026-12-01")

        self.assertEqual(columns(100, 25, -125), dict(transactionTitle="Merchant",
                                                      moneyIn=money(125), moneyOut=None))
        self.assertEqual(columns(-125, 25, 100, party=""), dict(transactionTitle="Opening capital",
                                                               moneyIn=None, moneyOut=money(-100)))
        self.assertEqual(columns(1, party="", detail={})["transactionTitle"], "Journal entry")
        self.assertEqual(columns(-75, original=2)["moneyOut"], money(-75))
        for row in [columns(-100, 100), columns(75, voided=True), columns(-75, day="2026-12-02"),
                    columns(0, 0, 90, kind="Invoice"), columns(0, 0, -90, kind="Bill")]:
            self.assertIsNone(row["moneyIn"])
            self.assertIsNone(row["moneyOut"])

    def test_transfer_is_reconciled_per_account(self):
        from operations import bank_state, bank_delta
        from ledger_views import money
        from twenty.records import project_lists
        today = "2026-12-01"
        transfer = dict(id=42, day=today, detail={"sourceRef": "00042"}, party="",
                        marked=[1, 2], cleared=[1], lines=[dict(account=1, value=-500),
                                                          dict(account=2, value=500)])
        accounts = [dict(id=i, name=str(i), role="BANK") for i in (1, 2)]
        book = dict(today=today, accounts=accounts, acts=[transfer])
        self.assertEqual(bank_delta(transfer, {1, 2}, today), 0)
        expected = [bank_state(transfer, i, today) for i in (1, 2)]
        self.assertEqual(expected, ["Reconciled", "Cleared"])
        lists = project_lists(book, lambda kind, pk: pk, money)
        for kind in ("ledgerBankLines", "ledgerReconciliationLines"):
            self.assertEqual([r["recordState"] for r in lists[kind]], expected)
            self.assertEqual([r["name"] for r in lists[kind]], ["00042", "00042"])

    def test_bank_movements_are_settled_only_on_their_date(self):
        from ledger_views import money, entry_status
        from twenty.records import project_lists
        today, tomorrow = "2026-12-01", "2026-12-02"
        def row(i, day, value, **extra):
            return dict(id=i, kind="Sale", day=day, detail={}, party="", num=str(i),
                        lines=[dict(account=1, value=value)], cleared=[], balance=0, **extra)
        book = dict(today=today, accounts=[dict(id=1, name="Bank", role="BANK")],
                    acts=[row(4, tomorrow, -30), row(3, tomorrow, 50),
                          row(2, today, 100, voided=True), row(1, today, 20)])
        def project():
            return project_lists(book, lambda kind, pk: f"{kind}/{pk}", money)
        before = project()
        self.assertEqual(entry_status(book["acts"][0], today), "Scheduled")
        for kind in ("ledgerBankLines", "ledgerReconciliationLines"):
            self.assertEqual([r["recordState"] for r in before[kind]], ["Open", "Voided", "Scheduled", "Scheduled"])
            for r in before[kind][1:]:
                self.assertIsNone(r["spent"])
                self.assertIsNone(r["received"])
        self.assertEqual(before["ledgerBankLines"][-1]["balance"], money(20))
        book["today"] = tomorrow
        after = project()
        self.assertEqual(after["ledgerBankLines"][-1]["balance"], money(40))
        self.assertEqual(after["ledgerReconciliationLines"][-1]["spent"], money(-30))
        self.assertEqual(after["ledgerBankLines"][-2]["received"], money(50))

    def test_projection_matches_all_table_fields_and_preserves_source_rows(self):
        from ledger_views import money
        from twenty.records import LISTS, project_lists

        day = "2026-12-01"
        txn = dict(kind="Sale", day=day, detail={}, party="Test", num="A", cleared=[1])
        book = dict(
            accounts=[dict(id=1, name="Bank", role="BANK")],
            acts=[dict(txn, id=2, lines=[dict(account=1, value=-25)]),
                  dict(txn, id=1, lines=[dict(account=1, value=150), dict(account=1, value=25)])],
            schedules=[dict(id=1, payload=dict(kind="Bill"), total=12345, frequency="Monthly", active=True, next_day=day)],
            budgets=[dict(account=1, month="2026-12", amount=5000)],
            loans=[dict(id=1, name="Paid loan", terms=[], paid=0)],
            jobs=[dict(id=1, name="Job")],
            holdings=[dict(id=1, symbol="AA", kind="Security", qty=1500000, quoted=day,
                           value=451, cost=320, gain=0)],
            sourceForms=[dict(id=1, title="Quote", kind="Estimate", amount="45.75",
                              currency="EUR", sourceId="001", day=day)],
            openingStock=[dict(id=1, name="Item", sku="007", quantity="2.5", value="15.25", day=day)],
            sourceEmployees=[dict(id=i, sourceId="", reason="Missing ID") for i in (1, 2)],
            sourceTime=[dict(id=1, sourceId="1", day="invalid", reason="Invalid date")],
            sourceDirectory=[dict(kind="Account", source_id="01", active=True)],
        )
        data = project_lists(book, lambda kind, pk: f"{kind}/{pk}", money)
        for key, _, _, cols in LISTS.values():
            rows = data["ledger" + key + "s"]
            self.assertTrue(rows)
            self.assertEqual(len({r["id"] for r in rows}), len(rows))
            for row in rows:
                self.assertEqual(set(row), {"id", "name"} | {col.split(":")[0] for col in cols[1:]})
        self.assertEqual(data["ledgerSchedules"][0]["amount"], money(-12345))
        self.assertEqual(data["ledgerBankLines"][-1]["balance"], money(150))
        self.assertEqual(data["ledgerBankLines"][0]["received"], money(175))
        self.assertIsNone(data["ledgerBankLines"][0]["spent"])
        self.assertEqual(data["ledgerBankLines"][1]["spent"], money(-25))
        self.assertIsNone(data["ledgerBankLines"][1]["received"])
        self.assertEqual(data["ledgerSourceForms"][0]["amount"],
                         {"currencyCode": "EUR", "amountMicros": "45750000"})
        self.assertEqual(data["ledgerHoldings"][0]["quantity"], 1.5)
        self.assertEqual(len(data["ledgerWorkRecords"]), 3)
        self.assertIsNone(data["ledgerWorkRecords"][-1]["entryDay"])
