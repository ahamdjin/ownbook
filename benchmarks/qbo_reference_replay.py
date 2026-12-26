"""Replay public REA accessibility snapshots. No network, credentials or real companies."""

import json
import sys
import tempfile
from pathlib import Path

import requests

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import qbo_aging
import qbo_outcomes
from qbo_backup import Capture
from qbo_reports import parse_report
from tests.test_qbo_backup import START, END


def strings(obj):
    if isinstance(obj, str):
        yield obj
    elif isinstance(obj, (list, dict)):
        for value in obj.values() if isinstance(obj, dict) else obj:
            yield from strings(value)


def sample(root, name, term):
    f = {"CreditCardPayment":"public", "ExchangeRate":"Exchangerate"}.get(name, name)
    file = next(root.glob("rea-qbo-*/" + f + "-doc.json"))
    record = json.loads(file.read_text())
    result = record["normalized_result"]
    assert result["browser"]["cleanup"] == "terminated-owned-process"
    text = max(strings(result), key=len)
    line = next(s for s in text.splitlines() if term in s and 'text: "{' in s)
    return json.loads(json.loads(line.split("text: ", 1)[1])), record["evidence_id"]


def main():
    out = {}
    with tempfile.TemporaryDirectory() as temp:

        def get(path, params):
            query = params.get("query", "")
            if query.startswith("SELECT COUNT") or (query and "STARTPOSITION 1 " not in query):
                # The public example only provides one page. Do not invent
                # a total or a successful end-of-list response.
                raise ValueError("No additional query in this public example")
            response = requests.Response()
            response.status_code = 200
            response._content = json.dumps(payload).encode()
            return response

        capture = Capture(Path(temp), "123", "sandbox", START, END, get)
        reports = [
            "BalanceSheet",
            "ProfitAndLoss",
            "TrialBalance",
            "JournalReport",
            "GeneralLedger",
        ]
        for name in [
            "Account",
            "CompanyCurrency",
            "ExchangeRate",
            "Purchase",
            "JournalEntry",
            "Deposit",
            "RefundReceipt",
            "Invoice",
            "Payment",
            "Bill",
            "BillPayment",
            "CreditCardPayment",
            "Customer",
            "Estimate",
            "PurchaseOrder",
            "SalesReceipt",
            "Item",
            "VendorCredit",
            "CreditMemo",
            "Attachable",
            "TaxPayment",
            "ReimburseCharge",
            "TaxClassification",
            *reports,
        ]:
            payload, evidence = sample(
                ROOT / "data",
                name,
                "ReportName" if name in reports else "QueryResponse",
            )
            # Replay unrelated public examples independently. Old fixture dates
            # from another company must not extend a report window in this check.
            capture.meta.pop("historyFrom", None)
            capture.dataset(name, name in reports)
            info = capture.meta["datasets"][name]
            out[name] = dict(
                evidence=evidence,
                count=info["count"],
                state=info["state"],
                errors=info.get("errors", []),
            )
            if name in ("Account","CompanyCurrency","ExchangeRate","Purchase","JournalEntry","RefundReceipt"):
                page = payload["QueryResponse"]
                assert info["count"] == len(page[name])
                if "totalCount" in page:
                    assert info["state"] == "saved"
                else:
                    assert info["state"] == "partial" and info["countMethod"] == "unavailable"
                    assert info["errors"][-1]["position"] == len(page[name]) + 1
            if name == "Deposit":
                rows=payload["QueryResponse"][name]
                # The public sample is an excerpt, not a complete ledger.
                assert info["state"]=="partial" and info["count"]==len(rows)==3
                assert info["sourceCount"]==8
                out[name]["declared"]=info["sourceCount"]
                out[name]["linkedTypes"]=sorted({l["TxnType"] for d in rows for part in d["Line"] for l in part.get("LinkedTxn",[])})
            if name=="Attachable":
                # The published query supplies IDs only. Never count an unrelated
                # detail sample as recovered or contact a public storage host.
                rows=payload["QueryResponse"]["Attachable"]
                assert len(rows)==2 and all(r.get("sparse") for r in rows)
                assert info["state"]=="partial" and len([e for e in info["errors"] if "id" in e])==2
                out[name]["unresolvedAttachmentIds"]=[r["Id"] for r in rows]
            if name in ("CreditMemo","VendorCredit"):
                records=payload["QueryResponse"][name]
                assert info["count"]==len(records) and len(records)>0
                out[name]["withRemainingAmount"]=sum("RemainingCredit" in row or "Balance" in row for row in records)
                if name=="CreditMemo":
                    assert {row["RemainingCredit"] for row in records} >= {0,50}
                else:
                    assert out[name]["withRemainingAmount"]<len(records)
            if name == "JournalReport":
                header = payload["Header"]
                zero = set()
                rows = list(
                    parse_report(
                        payload,
                        {"from": header["StartPeriod"], "through": header["EndPeriod"]},
                        True,
                        paired_accrual=True,
                        nonposting=zero,
                    )
                )
                zero.difference_update((r[0], r[1], r[2]) for r in rows)
                assert len(rows) == 29 and {r[0] for r in zero} == {
                    "73",
                    "76",
                    "79",
                    "82",
                }
                assert all(
                    sum(r[4] - r[5] for r in rows if r[0] == uid) == 0
                    for uid in {r[0] for r in rows}
                )
                out[name].update(
                    monetaryLines=len(rows),
                    nonposting=sorted(zero),
                    matchedGeneralLedger=False,
                )
            assert (
                json.loads((Path(temp) / info["responses"][0]["path"]).read_bytes())
                == payload
            )
        # Intuit publishes the company plan example in XML. Replay it through
        # capture, including storage of the unmodified source response.
        doc = next((ROOT / "data").glob("rea-qbo-*/Entitlements-doc.json"))
        record = json.loads(doc.read_text())
        result = record["normalized_result"]
        assert result["browser"]["cleanup"] == "terminated-owned-process"
        line = next(s for s in max(strings(result),key=len).splitlines() if "<EntitlementsResponse>" in s)
        xml = line.split("text: ",1)[1].strip(' "').encode()
        def features(path,params,accept):
            assert (path,params,accept)==("entitlements",{},"application/xml")
            response = requests.Response()
            response.status_code = 200
            response._content = xml
            return response
        with tempfile.TemporaryDirectory() as folder:
            probe = Capture(Path(folder), "123", "sandbox", START, END, features)
            probe.dataset("Entitlements")
            entry = probe.meta["datasets"]["Entitlements"]
            assert (Path(folder) / entry["responses"][0]["path"]).read_bytes() == xml
            plan = json.loads((Path(folder) / "entitlements.jsonl").read_bytes())
            assert len(plan["Entitlement"]) == 37
            out["Entitlements"] = dict(evidence=record["evidence_id"], count=entry["count"], state=entry["state"], features=len(plan["Entitlement"]))
        payload, evidence = sample(ROOT/"data","InventoryAdjustment","AdjustAccountRef")
        row = payload["InventoryAdjustment"]
        capture.discover({"LinkedTxn":[{"TxnType":"Inventory Qty Adjust","TxnId":row["Id"]}]})
        capture.dataset("InventoryAdjustment")
        info = capture.meta["datasets"]["InventoryAdjustment"]
        assert info["state"]=="partial" and info["count"]==1
        assert json.loads((Path(temp)/"inventory_adjustment.jsonl").read_bytes()) == row
        out["InventoryAdjustment"]=dict(evidence=evidence,count=info["count"],state=info["state"],linkedOnly=True)
        assert out["CreditCardPayment"]["count"] == 2
        assert out["TaxPayment"]["state"] == "partial"
        assert out["Customer"]["state"] == "partial"
        assert out["ReimburseCharge"]["count"] == 1
    for doc,role,mode in [("ARAgingSummary","Customer","summary"),("APAgingSummary","Vendor","summary"),("ARAgingDetail","Customer","detail"),("APAgingDetail","Vendor","detail")]:
        body,evidence=sample(ROOT/"data",doc,"ReportName")
        h=body["Header"]
        name=h["ReportName"]
        if doc=="APAgingSummary":
            rows=qbo_aging.read_summary(body,role,h["EndPeriod"])
            assert sum(rows.values())==124167 and rows["56"]==-4600
            out[name]=dict(evidence=evidence,parties=len(rows),total=qbo_aging.money(sum(rows.values())))
        else:
            check=qbo_aging.compare({},{"through":h["EndPeriod"]},{name:body})[role][mode]
            assert check["state"]=="unchecked" and ("filter" if mode=="summary" else "IDs") in check["reason"]
            out[name]=dict(evidence=evidence,**check)
    for kind in sorted(qbo_outcomes.VOID_TYPES):
        payload,evidence=sample(ROOT/"data",kind,"Voided")
        record=payload[kind]
        assert qbo_outcomes.void_candidate(kind,record)
        out["Voided"+kind]=dict(evidence=evidence,sourceId=record["Id"],voidCandidate=True)
    print(json.dumps(out, indent=2))


if __name__ == "__main__":
    main()
