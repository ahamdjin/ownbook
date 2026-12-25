"""Point to surviving source records when Intuit withholds complete datasets."""
import json

from qbo_migration import filename
from qbo_reports import column, sections, token


def rows(files, name):
    for pos, line in enumerate(files.get(filename(name), b"").splitlines(), 1):
        obj = json.loads(line)
        if isinstance(obj, dict):
            yield pos, obj


def sales_tax_rows(files):
    # Index original rows only. There is no reliable filing period, filing
    # status or tax basis for a replacement statutory report here.
    for kind in ("Invoice", "SalesReceipt", "CreditMemo", "RefundReceipt"):
        for pos, obj in rows(files, kind):
            tax = obj.get("TxnTaxDetail")
            if isinstance(tax, dict) and ("TotalTax" in tax or tax.get("TaxLine")):
                yield dict(file=filename(kind), record=pos, type=kind, id=obj.get("Id"),
                           date=obj.get("TxnDate"), number=obj.get("DocNumber"),
                           currency=(obj["CurrencyRef"].get("value")
                                     if isinstance(obj.get("CurrencyRef"), dict) else None),
                           tax=tax)


def payment_rows(files):
    for name in ("JournalReport", "GeneralLedger"):
        for pos, report in rows(files, name):
            try:
                cols = [column(c) for c in report["Columns"]["Column"]]
                index = cols.index("type")
                for line, (_, cells) in enumerate(sections(report["Rows"]["Row"]), 1):
                    cell = cells[index]
                    if token(cell.get("value", "")) == "salestaxpayment" and cell.get("id"):
                        yield dict(file=filename(name), record=pos, line=line,
                                   id=cell["id"], columns=cols, values=cells)
            except (AttributeError, KeyError, ValueError, IndexError, TypeError):
                # Optional navigation only. Verification still requires the
                # complete original reports and a balanced matching pair.
                continue


def annotate(files, coverage):
    missing = {r["name"]: r for r in coverage if r["state"] in ("unavailable", "partial")}
    evidence = {}

    def add(kind, records, message):
        if records:
            evidence[kind] = records
            row = missing[kind]
            row["warnings"] = [*row["warnings"], dict(reason=message)]

    if "TaxSummary" in missing:
        taxes = list(sales_tax_rows(files))
        add("TaxSummary", taxes, f"{len(taxes)} sales records have tax details. "
            "See the original documents and receipt.json under relatedRecords. "
            "Obtain the tax summary separately from QuickBooks.")
    if "TaxPayment" in missing:
        payments = list(payment_rows(files))
        sources = {str(row["id"]) for row in payments}
        add("TaxPayment", payments, f"{len(sources)} distinct sales tax payment IDs appear "
            "in the accounting reports. See relatedRecords in receipt.json. "
            "Payment filings and original tax forms are unconfirmed.")
    if "LinkedRecords" in missing:
        absent = {(err.get("entity"), err.get("id")) for err in missing["LinkedRecords"]["errors"]}
        found = []
        for pos, obj in rows(files, "Invoice"):
            txn = obj.get("LinkedTxn", [])
            for link in txn if isinstance(txn, list) else [txn]:
                if (isinstance(link, dict) and link.get("TxnType") == "TimeActivity"
                        and ("TimeActivity", str(link.get("TxnId"))) in absent):
                    found.append(dict(file=filename("Invoice"), record=pos, type="Invoice",
                                      id=obj.get("Id"), number=obj.get("DocNumber"),
                                      timeActivityId=link["TxnId"]))
        if found:
            labels = ", ".join(sorted({str(r["number"] or r["id"]) for r in found})[:10])
            add("LinkedRecords", found, f"Review billed lines on invoices including {labels}. "
                "The original time entries were unavailable. See Record links for the invoice copies.")
    return evidence
