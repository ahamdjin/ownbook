"""Generate independent evidence failures after serializing a valid company."""
import base64
import csv
import io
import random
import re
import zipfile
from datetime import date

FAULTS = {
    "blank_report": "recognized header",
    "footer_basis": "accrual basis",
    "paged_basis": "accrual basis",
    "interleaved_basis": "accrual basis",
    "statement_conflict": "conflicting currency",
    "statement_window": "outside the selected",
    "nested_currency": "another currency",
    "header_owner": "different company ID",
    "header_currency": "another currency",
    "header_basis": "accrual basis",
    "csv_quotes": "CSV quotes",
    "csv_encoding": "UTF-8",
    "alternate_document_id": "conflicting payment target",
    "bank_party": "bank contact",
    "bank_clear_conflict": "Bank history contradicts",
    "bank_payment_role": "conflicting bank",
    "allocation_role": "conflicting bill|target type|wrong party",
    "bank_document": "bank contact",
    "payment_party": "contact|name",
    "payment_reference": "payment.*(reference|column)",
    "draft_document": "draft|approval|approved",
    "nonposting": "posting|approved",
    "unapproved_payment": "posting|approved",
    "paid_flag": "paid|balance",
    "conflicting_gross": "total|document amount",
    "journal_contact": "conflicting journal|conflicting contact|matching customer",
    "journal_net": "net amount|journal amount|debit or credit",
    "wrong_closing": "closing balance|trial balance",
    "statement_sides": "bank|debit|statement",
    "trial_footer": "grand total",
    "paid_alias": "paid|credited",
    "issue_date": "date|matching number",

    "foreign_owner": "different company",
    "bank_currency": "currency|USD",
    "deleted_allocation": "deleted|approved|inactive",
    "void_flag": "void",
    "wrong_side": "bill|target type",
    "wrong_applied": "payment amount|allocation amount",
    "wrong_summary_tax": "tax",
    "lost_header": "header|recognize",
    "bad_period": "period|outside",
    "bad_subtotal": "subtotal",
    "bad_date_column": "date|period",
    "mixed_evidence": "different company|currency|USD|void|approved|deleted|tax|period",
}


def remember_previous_heading(db, provider, payload):
    """An older export had a second heading below the suggested one."""
    from preservation.mapping import revise

    older = dict(payload, files=[f.copy() for f in payload["files"]])
    report = next(f for f in older["files"] if f["name"] == "Dispatch notes.csv")
    first, rest = base64.b64decode(report["data"]).split(b"\n", 1)
    report["data"] = base64.b64encode(first + b"\nInvoice Number,Box\n" + rest).decode()
    key, review = provider.save(db, older)
    index = next(i for i, r in enumerate(review["reports"]) if r["file"] == report["name"])
    _, result = revise(db, dict(revisionOf=key, report=index, header=1,
                                columns=["", ""], remember=True))
    if result["reports"][index]["table"]["header"] != 1:
        raise AssertionError("Could not select the original dispatch heading")


def wrap_zip(payload, name, body):
    outer = io.BytesIO()
    with zipfile.ZipFile(outer, "w", zipfile.ZIP_DEFLATED) as bundle:
        bundle.writestr("Bills and invoices/" + name, body)
    payload["files"] = [dict(name="Reports.zip", data=base64.b64encode(outer.getvalue()).decode())]


def statement_layout(payload, closing, *, defect=None):
    """A populated spacer or orphan value must not hide behind a correct closing balance."""
    heading = ["", payload["through"], "", "Note"]
    rows = [heading, ["Checking", closing, "", "Year end"]]
    if defect == "row":
        rows.append(["", "123456"])
    elif defect in ("heading", "period"):
        if defect == "period":
            heading[2] = "Feb " + payload["through"][2:4]
        rows[1][2] = "123456"
    elif defect is not None:
        raise ValueError(defect)
    data = io.StringIO()
    csv.writer(data).writerows(rows)
    payload["files"].append(dict(name="Balance Sheet.csv", data=base64.b64encode(data.getvalue().encode()).decode()))


def bundle(payload, seed):
    """Repackage a valid export without changing any expected amounts or identities."""
    separator = (",", ";", "\t")[seed % 3]
    ending = ("\r\n", "\n", "\r")[(seed // 3) % 3]
    payload["dateOrder"] = "DMY"
    for key in ("from", "through"):
        payload[key] = payload[key].replace("-", "")
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as archive:
        for item in payload["files"]:
            source = io.StringIO(base64.b64decode(item["data"]).decode(), newline="")
            out = io.StringIO(newline="")
            writer = csv.writer(out, delimiter=separator, lineterminator=ending, quoting=csv.QUOTE_ALL)
            if item["name"] == "Trial Balance.csv":
                writer.writerows([["Company ID", payload["companyId"]], ["Currency", "USD"],
                                  ["Accounting Basis", "Accrual"]])
            for row in csv.reader(source):
                writer.writerow([date.fromisoformat(v).strftime("%d/%m/%Y")
                                 if re.fullmatch(r"\d{4}-\d\d-\d\d", v) else v for v in row])
            member = zipfile.ZipInfo("Export/" + item["name"])
            archive.writestr(member, out.getvalue().encode("utf-8-sig"))
    wrap_zip(payload, "Financials.zip", buf.getvalue())


def catalog_keys(payload, xero, seed, defect=None):
    """Keep identical product names and vary only the identifiers across exports."""
    name = "Items.csv" if xero else "Products and services.csv"
    item = next(f for f in payload["files"] if f["name"] == name)
    rows = list(csv.reader(io.StringIO(base64.b64decode(item["data"]).decode())))
    index = 0 if xero else 4
    rows[0][index] = ("Item Code", "SKU", "Product Code")[seed % 3]
    rows[0].extend(["Product ID", "Item ID", "Product Code" if seed % 3 != 2 else "SKU"])
    rooms = [["Product ID", "Stock room"]]
    for i, row in enumerate(rows[1:]):
        code = row[index]
        uid = "00" + str(seed) + code
        rooms.append([uid, "Room " + code])
        if i == 1 and defect == "reuse":
            uid = rows[1][-3]
        row.extend([uid, "999" if i == 1 and defect == "id" else uid,
                    "999" if i == 1 and defect == "sku" else code])
    buf = io.StringIO()
    csv.writer(buf).writerows(rows)
    item["data"] = base64.b64encode(buf.getvalue().encode()).decode()
    buf = io.StringIO()
    csv.writer(buf).writerows(rooms)
    payload["files"].append(dict(name="Warehouse.csv", data=base64.b64encode(buf.getvalue().encode()).decode()))


def pending_payment(journal, history, bank, reference, closing, conflict):
    """One cleared payment is still outside the reconciled closing balance."""
    journal[0].append("Cleared")
    for line in journal[1:]:
        if line[4] == reference and line[5] == bank:
            line.append("No" if conflict else "Yes")
        else:
            line.append("")
    history[0].append("Is Reconciled")
    for row in history[1:]:
        if row[3] == "Yes":
            row[4] = closing
        row.append("No" if row[1] == reference else row[3])


def mutate(payload, xero, seed, fault):
    rng = random.Random(seed)
    files = {f["name"][:-4]: f for f in payload["files"]}
    applications = "Allocations" if xero else "Payments"
    sales = "Invoices" if xero else "Open Invoices"
    directory = "Contacts" if xero else "Customers"

    def change(name, header, value):
        f = files[name]
        rows = list(csv.reader(io.StringIO(base64.b64decode(f["data"]).decode())))
        if header is None:
            rows = rows[1:]
        elif header == "Target ID":
            rows[0][rows[0].index(header)] = value
        else:
            position = rng.randrange(len(rows[0])+1)
            for i, row in enumerate(rows):
                row.insert(position, header if not i else value)
        buf = io.StringIO()
        csv.writer(buf).writerows(rows)
        f["data"] = base64.b64encode(buf.getvalue().encode()).decode()

    def add(title, body):
        payload["files"].append(dict(name=title+".csv", data=base64.b64encode(body.encode()).decode()))

    year = int(payload["through"][:4])
    if fault == "footer_basis":
        add("Profit and Loss", f"Account,{year}\nCash Basis 12/31/{year} 11:30 AM\n")
    elif fault == "paged_basis":
        footer = rng.choice(["Page 1/2,Cash Basis", "Cash Basis | Page 1 of 2",
                             f"Printed 12/31/{year} | Reporting Basis: Cash | Page 2 of 3"])
        add("Profit and Loss", f"Account,{year}\n{footer}\n")
        bundle(payload, seed)
    elif fault == "interleaved_basis":
        stamp = rng.choice([f"Printed December 31 {year}", f"Run date: 12/31/{year}",
                            f"Report generated on 31 December {year}"])
        parts = ["Cash Basis", "Page 1 of 2", stamp]
        rng.shuffle(parts)
        if seed % 5 == 0:
            parts = [stamp, "Cash Basis", "Run time: 09:15 GMT+05:00"]
        elif seed % 5 == 1:
            parts = [f"Report generated on {year}-12-31T14:30:00Z", "Cash Basis", "Page 1 of 2"]
        add("Profit and Loss", f"Account,{year}\n" + " | ".join(parts) + "\n")
        bundle(payload, seed)
    elif fault == "statement_conflict":
        add("Profit and Loss", f"Account,{year},Currency,Currency\nFees,0,EUR,USD\n")
    elif fault == "statement_window":
        if xero:
            f = files["Trial Balance"]
            end = payload.pop("through")
            f["data"] = base64.b64encode(f"As of {end}\n".encode() + base64.b64decode(f["data"])).decode()
        add("Profit and Loss", f"Account,Jan {year+1}\nFees,0\n")
    elif fault == "bank_clear_conflict":
        bundle(payload, seed)
    elif fault == "nested_currency":
        change("Trial Balance", "Currency", "EUR")
        bundle(payload, seed)
    elif fault == "blank_report":
        add("Bank Reconciliation Report", "\ufeff")
    elif fault in ("header_owner", "header_currency", "header_basis"):
        f = files["Trial Balance"]
        label = {"header_owner": "Company ID: 000000991", "header_currency": "Currency: EUR",
                 "header_basis": "Reporting basis: Cash"}[fault]
        f["data"] = base64.b64encode((label+"\n").encode()+base64.b64decode(f["data"])).decode()
    elif fault in ("csv_quotes", "csv_encoding"):
        body = b'Name,Note\nAlex,"unfinished' if fault == "csv_quotes" else b"\xef\xbb\xbfName,Note\nAlex,\xff"
        payload["files"].append(dict(name="Customer notes.csv", data=base64.b64encode(body).decode()))
    elif fault == "alternate_document_id":
        change(applications, "Sales Invoice ID", "WRONG-ID")
    elif fault in ("bank_payment_role", "allocation_role"):
        # Keep every value valid. Only the role implied by the header is wrong.
        f = files["Bank Reconciliation" if fault == "bank_payment_role" else applications]
        rows = list(csv.reader(io.StringIO(base64.b64decode(f["data"]).decode())))
        rows[0].append(rng.choice(["Bill Payment Number", "Bill Payment No", "Bill Payment Ref"]))
        for row in rows[1:]:
            row.append(row[1] if fault == "bank_payment_role" or xero else row[0])
        buf = io.StringIO()
        csv.writer(buf).writerows(rows)
        f["data"] = base64.b64encode(buf.getvalue().encode()).decode()
    elif fault == "bank_party":
        change("Bank Reconciliation", "Customer Name", "Mismatched customer")
    elif fault == "bank_document":
        change("Bank Reconciliation", "Invoice Number", "INV-WRONG")
    elif fault == "payment_party":
        change(applications, "Customer Name", "Mismatched customer")
    elif fault == "payment_reference":
        change(applications, "Payment Reference", "PAY-WRONG")
    elif fault == "draft_document":
        header = rng.choice(["Approval Status", "Is Draft"])
        change(sales, header, "Yes" if header == "Is Draft" else "Draft")
    elif fault == "nonposting":
        change("Journal", rng.choice(["Posting", "Is Posting", "Posted", "Is Posted"]), "No")
    elif fault == "unapproved_payment":
        change(applications, "Status", "Not approved")
    elif fault == "paid_flag":
        change(sales, "Is Paid", "True")
    elif fault == "conflicting_gross":
        change(sales, "Total Amount", "999999999")
    elif fault == "paid_alias":
        change(sales, "Paid Amount", "999999999")
    elif fault == "issue_date":
        change(sales, "Transaction Date" if xero else "Invoice Date", "2001-01-01")
    elif fault == "journal_contact":
        change("Journal", "Contact ID", "WRONG-CONTACT")
    elif fault == "journal_net":
        change("Journal", "Net Amount", "999999999")
    elif fault == "wrong_closing":
        change("Trial Balance", "Closing Balance", "999999999")
    elif fault == "statement_sides":
        change("Bank Reconciliation", "Debit", "0")
        change("Bank Reconciliation", "Credit", "999999999")
    elif fault == "trial_footer":
        f = files["Trial Balance"]
        rows = list(csv.reader(io.StringIO(base64.b64decode(f["data"]).decode())))
        if xero:
            for i, row in enumerate(rows):
                row.insert(1, "Account Name" if not i else "")
        rows.append(([""] if xero else []) + ["Total", "123456.78", "1.23"])
        buf = io.StringIO()
        csv.writer(buf).writerows(rows)
        f["data"] = base64.b64encode(buf.getvalue().encode()).decode()
    elif fault == "foreign_owner":
        change(rng.choice(list(files)), "Tenant ID" if xero else "Company ID", "999999999999")
    elif fault == "bank_currency":
        change("Bank Reconciliation", rng.choice(["Currency", "Currency Code"]), "EUR")
    elif fault == "deleted_allocation":
        change(applications, "Status", "DELETED")
    elif fault == "void_flag":
        change(rng.choice([sales, "Journal", applications]), "Voided", "Yes")
    elif fault == "wrong_side":
        change(applications, "Target ID", "Bill ID")
    elif fault == "wrong_applied":
        change(applications, "Amount", "0.00")
    elif fault == "wrong_summary_tax":
        change(sales, "Total Tax", "99999999")
    elif fault == "lost_header":
        change(directory, None, None)
    elif fault == "bad_period":
        add("Profit and Loss", f"Account,{year+1}\nNet Income,0\n")
    elif fault == "bad_subtotal":
        change(sales, "Subtotal", "99999999")
    elif fault == "bad_date_column":
        add("Balance Sheet", f"Account,{year}-12-31,{year}-11-31\nChecking,,9999\n")
    elif fault == "mixed_evidence":
        change(directory, "Tenant ID" if xero else "Company ID", "999999999999")
        change("Bank Reconciliation", "Currency", "EUR")
        change(applications, "Status", "Deleted")
        change(sales, "Total Tax", "99999999")
        change("Journal", "Voided", "Yes")
        add("Profit and Loss", f"Account,{year+1}\nNet Income,0\n")
    else:
        raise AssertionError(fault)
    rng.shuffle(payload["files"])
