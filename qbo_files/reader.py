"""Recognize QuickBooks reports and their column aliases."""

from migration import require
from qbo_reports import token

from .checks import STAMP

# Retain the existing import path for callers of the original file reader.
from preservation.reader import amount, day, original, tables, text


HEADERS = {
    "date": "date transactiondate txndate",
    "type": "type transactiontype txntype",
    "ref": "num no number docnumber ref refno reference transactionnumber transactionno",
    "id": "id transactionid txnid transid",
    "name": "name customer vendor customername vendorname supplier suppliername customerfullName displayname customercontact vendorcontact",
    "memo": "memo memodescription description",
    "account": "account accountname accountfullname fullaccountname distributionaccount accountfullName",
    "debit": "debit debits dr",
    "credit": "credit credits cr",
    "amount": "amount netamount",
    "role": "accounttype",
    "due": "duedate",
    "balance": "openbalance balanceopen amountdue",
    "email": "email emailaddress primaryemail",
    "address": "address billingaddress billaddress",
    "item": "productservice productservicename item itemname productname",
    "price": "salesprice salespricerate rate price unitprice",
    "income": "incomeaccount",
    "target": "invoiceno invoicenumber billno billnumber appliedto appliedtoref invoice bill",
    "payment": "paymentno paymentnumber paymentref paymentreference",
    "paymentid": "paymentid",
    "targetid": "targetid",
    "applied": "amountapplied appliedamount applied paymentamount",
    "currency": "currency currencycode",
}
ALIASES = {v.lower(): k for k, vs in HEADERS.items() for v in vs.split()}


def classify(title, rows, *, open_reports=False, custom=False, origin=None, audit=False):
    for i, row in enumerate(rows[:32]):
        header = [ALIASES.get(token(v), token(v)) for v in row]
        if audit == 2:
            aliases = {"billpaymentid":"paymentid", "billpaymentno":"payment", "paymentdate":"date",
                       "clientid":"customerid", "supplierid":"vendorid", "appliedtoid":"targetid"}
            if (origin or {}).get("connectionVersion"):
                from preservation.connections import reference_headings
                reference_headings(row, header, xero=False, origin=origin)
            header = [aliases.get(k, k) for k in header]
            if {"payment", "paymentid", "applied"} & set(header):
                header = ["targetid" if k in ("invoiceid", "billid") else k for k in header]
        h = set(header)
        hints = token(title + " " + " ".join(" ".join(x) for x in rows[:i]))
        kind = None
        if (open_reports and (origin or {}).get("strict") == 2
                and ("openinvoices" in hints or "unpaidbills" in hints)):
            from preservation.financial_columns import document_headings
            document_headings(row, header, xero=False)
            h = set(header)
        if open_reports and ("openinvoices" in hints or "unpaidbills" in hints) and (
            "balance" in h or "date" in h and ("ref" in h or "type" in h)
        ):
            kind = "OpenInvoices" if "openinvoices" in hints else "UnpaidBills"
        elif (audit == 2 and {"payment", "paymentid", "ref"} & h and {"target", "targetid"} & h
              and {"applied", "amount"} & h and not {"debit", "credit"} & h) or (
            audit != 2 and {"paymentid", "targetid", "applied"} <= h) or (
            ("payment" in h or "ref" in h)
            and "target" in h
            and ("applied" in h or "amount" in h) and (audit != 2 or not {"debit","credit"} & h)
        ):
            kind = "Applications"
        elif (
            "date" in h
            and ("type" in h or "id" in h)
            and (
                {"debit", "credit"} <= h or ("generalledger" in hints and "amount" in h)
            )
        ):
            kind = (
                "GeneralLedger"
                if "generalledger" in hints or "amount" in h and "debit" not in h
                else "Journal"
            )
        elif {"debit", "credit"} <= h and "trialbalance" in hints:
            kind = "TrialBalance"
        elif (
            ("role" in h or "type" in h)
            and ("account" in h or "name" in h)
            and (
                "accountlist" in hints
                or "chartofaccounts" in hints
                or "role" in h
                or "accounts" in hints
            )
        ):
            kind = "Account"
        elif origin and origin.get("layout") and "item" in h and not ({"type","price","income"} & h) and not ("productsandservices" in hints or "itemlist" in hints):
            continue
        elif "item" in h or "price" in h and "name" in h:
            kind = "Item"
        elif "name" in h and ("email" in h or "address" in h or len(h) == 1 or
                            (audit and h.intersection({"phone", "phonenumber", "mobile"}))):
            if "vendor" in hints or "supplier" in hints or "vendor" in map(token, row):
                kind = "Vendor"
            elif "customer" in hints or "customer" in map(token, row):
                kind = "Customer"
        if not kind:
            continue
        if origin:
            origin["header"] = i
        from preservation.manual import custom_columns, collect
        columns = {}
        if (custom and kind in ("Account", "Customer", "Vendor", "Journal")) or (
            custom == 4 and kind in ("Item", "OpenInvoices", "UnpaidBills")
        ):
            # Standard report metadata and line-level dimensions are not document fields.
            known = set(ALIASES) | set(HEADERS) | {
                "detailtype", "accountnumber", "accountno", "split", "splitaccount",
                "class", "location", "department", "balance", "runningbalance",
                "taxcode", "taxamount", "quantity", "qty", "lineid", "status",
                "phone", "mobile", "fax", "website", "company", "companyname",
                "terms", "paymentmethod", "cleared", "clr", "accountcode",
            }
            if custom == 4:
                known.update({"sku", "salesdescription", "purchasedescription", "purchasecost", "cost",
                              "quantityonhand", "expenseaccount", "salesaccount", "taxable"})
            if audit == 2 and kind in ("Journal", "OpenInvoices", "UnpaidBills"):
                known.update({"lineamount", "unitamount", "discountrate", "discountamount", "discount"})
            if (origin or {}).get("strict") == 2:
                from preservation.financial_columns import controls
                known.update(controls(kind))
                if kind in {"Customer", "Vendor"}:
                    known.discard("companyname")
            columns = custom_columns(row, discover=custom in (2, 4), known=known)
        if origin and origin.get("layout"):
            origin["customColumns"] = [list(pair) for pair in columns.items()]
        from preservation.financial_columns import date_columns, merge_dates
        dates = date_columns(header, row, origin)
        result = []
        for n, vals in enumerate(rows[i + 1 :], i + 2):
            if not any(vals):
                continue
            require(
                not any(vals[len(header) :]), f"{title} row {n} exceeds header width."
            )
            # Intuit prints a timestamp below contacts in the blank gutter
            # and below accounts in the first column. Keep the raw audit row.
            if (
                audit == 2
                and ((kind in ("Customer", "Vendor") and not row[0])
                     or (kind == "Account" and header[0] == "account"))
                and not any(vals[1:])
                and STAMP.fullmatch(vals[0])
                and not any(any(rest) for rest in rows[n:])
            ):
                continue
            d = {"_row": str(n), "_label": next(v for v in vals if v), "_title": title}
            if origin and origin.get("layout") and kind in ("Customer","Vendor","Account","Item"):
                from preservation.mapping import source_keys
                d["_keys"] = source_keys(row, vals)
            cells = merge_dates(dates, vals, origin, f"{title} row {n}")
            for j, (k, v) in enumerate(zip(header, cells)):
                if not v:
                    continue
                if not k:
                    k = "_group" + str(j)
                if audit == 2 and k in d and d[k] != v and (k in {"customerid", "vendorid", "invoiceid", "billid"}
                        or kind in ("Applications", "OpenInvoices", "UnpaidBills") and k in HEADERS):
                    raise ValueError(f"{title} row {n} has conflicting payment {k} columns.")
                if k in d and d[k] != v and k in HEADERS:
                    if not (origin or {}).get("strict") and k in ("name", "memo", "balance", "address", "email"):
                        continue
                    raise ValueError(f"{title} row {n} has ambiguous {k} columns.")
                d[k] = v
            if extras := collect(columns, vals):
                d["_custom"] = extras
            result.append(d)
        return kind, result
    return "Archive only", []
