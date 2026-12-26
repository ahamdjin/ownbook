"""Offline checks for the response shapes in the US Intuit sandbox."""
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

import requests

import qbo_backup as backup
from preservation import changes, rates
from tests.test_qbo_backup import START, END, response


class SandboxCoverage(TestCase):
    def cap(self, get):
        root = Path(self.enterContext(TemporaryDirectory()))
        return backup.Capture(root, "123", "sandbox", START, END, get)

    def test_rate_history_splits_full_pages_by_date_for_active_and_inactive_codes(self):
        calls = []

        def get(path, params):
            query = params["query"]
            calls.append(query)
            code = query.split("'")[1]
            rows = [
                dict(SourceCurrencyCode=code, TargetCurrencyCode="USD",
                     Rate=i, AsOfDate=f"2026-01-0{i}")
                for i in (1, 2)
                if ("AsOfDate >=" not in query or i == 2)
                and ("AsOfDate <=" not in query or i == 1)
            ]
            return response({"QueryResponse": dict(
                ExchangeRate=rows, startPosition=1, maxResults=len(rows),
                totalCount=len(rows)
            )})

        cap = self.cap(get)
        cap.meta["datasets"]["Preferences"] = dict(kind="entity")
        (cap.folder / "preferences.jsonl").write_text(json.dumps(dict(
            CurrencyPrefs=dict(HomeCurrency=dict(value="USD")),
            CustomField=[dict(CurrencyRef=dict(value="JPY"))],
        )))
        cap.meta["datasets"]["CompanyCurrency"] = dict(kind="entity")
        (cap.folder / "company_currency.jsonl").write_text('{"Code":"CAD","Active":false}\n')
        with patch.object(backup, "MAX_PAGE_SIZE", 2):
            cap.dataset(rates.NAME)
        info = cap.meta["datasets"][rates.NAME]
        self.assertEqual(info["finishedCurrencies"], ["CAD", "USD"])
        self.assertEqual(info["count"], 4)
        self.assertEqual(len(calls), 6)
        self.assertEqual(info["state"], "saved")

    def test_unpartitionable_rate_page_never_marked_complete(self):
        def get(path, params):
            return response({"QueryResponse": {"ExchangeRate": [dict(
                SourceCurrencyCode="USD", TargetCurrencyCode="USD",
                Rate=1, AsOfDate="2026-01-01"
            )]}})
        cap = self.cap(get)
        with patch.object(rates, "currencies", return_value=["USD"]), patch.object(backup, "MAX_PAGE_SIZE", 1):
            cap.dataset(rates.NAME)
        info = cap.meta["datasets"][rates.NAME]
        self.assertEqual(info["state"], "unavailable")
        self.assertEqual(info["finishedCurrencies"], [])
        self.assertEqual(len(info["responses"]), 1)

    def test_recurring_wrapper_uses_template_ref_preserving_raw_payload(self):
        template = dict(Bill=dict(
            Id="20", RecurDataRef=dict(value="2"), RecurringInfo=dict(Active=True),
            SyncToken="3", TotalAmt=450
        ))
        raw = dict(CDCResponse=[dict(QueryResponse=[dict(RecurringTransaction=[template])])])
        self.assertEqual(changes.unpack(raw)[1], set())
        self.assertEqual(changes.identity("RecurringTransaction", template), "2")
        self.assertIsNone(changes.identity("RecurringTransaction", {"Bill": {"Id":"20"}}))
        files = {
            changes.FILE: json.dumps(next(changes.replay([("one", json.dumps(raw))]))).encode(),
            "recurring_transaction.jsonl": json.dumps(template).encode()
        }
        info = dict(datasets={changes.NAME: dict(requested=["RecurringTransaction"])})
        self.assertEqual(changes.compare(files, info)["conflicts"], [])
        template["Bill"]["TotalAmt"] = 900
        files["recurring_transaction.jsonl"] = json.dumps(template).encode()
        self.assertEqual(changes.compare(files, info)["conflicts"][0]["id"], "2")

    def test_only_specific_singleton_faults_are_plan_or_region_limits(self):
        def get(path, params):
            kind = params["entities"].split(",")[0]
            if kind == "Account":
                return response(dict(CDCResponse=[dict(QueryResponse=[{}])]))
            error = response({"Fault": {"Error": [{
                "code": "9347" if kind == "ChangeOrder" else "5030",
                "Message": "do not echo payloads"
            }]}})
            error.status_code = 400
            raise requests.HTTPError(response=error)
        cap = self.cap(get)
        with patch.object(backup, "ENTITIES_ALL", ("TaxPayment", "ChangeOrder", "Invoice", "Account")):
            cap.dataset(changes.NAME)
        info = cap.meta["datasets"][changes.NAME]
        self.assertEqual(info["checked"], ["Account"])
        self.assertEqual(info["unsupported"], {"ChangeOrder":"9347","TaxPayment":"5030"})
        self.assertEqual(info["state"], "unavailable")
        self.assertEqual(len(info["errors"]), 1)
        self.assertNotIn("do not echo", str(info))

    def test_report_evidence_does_not_fill_missing_originals(self):
        from preservation.coverage import annotate
        data = dict(Id="106", DocNumber="1034", TxnTaxDetail=dict(TotalTax="7.80"),
                    LinkedTxn=[dict(TxnId="53", TxnType="TimeActivity")])
        missing = dict(state="unavailable", warnings=[], errors=[dict(entity="TimeActivity", id="53")])
        coverage = [dict(name=name, **missing) for name in ("TaxSummary", "LinkedRecords")]
        result = annotate({"invoice.jsonl": json.dumps(data).encode()}, coverage)
        self.assertEqual(result["TaxSummary"][0]["tax"], data["TxnTaxDetail"])
        self.assertEqual(result["LinkedRecords"][0]["timeActivityId"], "53")
        self.assertTrue(all(r["state"] == "unavailable" for r in coverage))

    def test_actual_opening_adjustment_requires_the_item_date_and_equity(self):
        from qbo_inventory import movements
        day = "2026-11-20"
        rows = [("110", day, "Inventory Adjust", k, dr, cr, "START")
                for k, dr, cr in (("81", 1600, 0), ("34", 0, 1600))]
        item = dict(Type="Inventory", Id="11", InvStartDate=day, AssetAccountRef=dict(value="81"))
        adjustment = dict(Id="110", TxnDate=day, DocNumber="START",
                          AdjustAccountRef=dict(value="34"),
                          Line=[dict(ItemAdjustmentLineDetail=dict(ItemRef=dict(value="11"), QtyDiff=16))])
        accounts = {"81": dict(AccountType="Other Current Asset", AccountSubType="Inventory"),
                    "34": dict(AccountType="Equity", AccountSubType="OpeningBalanceEquity")}
        e = dict(Account=accounts, InventoryAdjustment=[adjustment], Item=[item])
        self.assertFalse(movements(e, rows, rows, {})["110"]["reportOnly"])
        item["InvStartDate"] = "2026-11-19"
        with self.assertRaises(ValueError):
            movements(e, rows, rows, {})
        item["InvStartDate"] = day
        accounts["34"]["AccountSubType"] = "Other"
        with self.assertRaises(ValueError):
            movements(e, rows, rows, {})

    def test_us_line_tax_codes_are_flags_only_in_the_correct_context(self):
        from preservation import links
        coverage = [dict(name="Invoice", kind="entity", files=["invoice.jsonl"])]
        invoice = dict(Id="106", TxnTaxCodeRef=dict(value="TAX"), LinkedTxn=[
            dict(TxnType="StatementCharge", TxnId="29")], Line=[
            dict(SalesItemLineDetail=dict(TaxCodeRef=dict(value=flag)))
            for flag in ["TAX", "NON", "999"]])
        files = {"invoice.jsonl": json.dumps(invoice).encode(), "company_info.jsonl": b'{"Country":"US"}'}
        summary, data = links.index(files, coverage, keep=True)
        self.assertEqual(links.index(files, coverage)[0], summary)
        self.assertEqual(summary["unresolved"], 3)
        self.assertEqual(summary["builtin"], 2)
        self.assertEqual([r["state"] for r in data if r["target"]["id"] == "29"], ["unsupported"])
        files["company_info.jsonl"] = b'{"Country":"CA"}'
        self.assertEqual(links.index(files, coverage)[0]["unresolved"], 5)
