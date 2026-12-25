"""Read USD accrual exports into the existing XeroTrust journal contract."""

from collections import defaultdict
from hashlib import sha256

from migration import require
from preservation.reader import amount, day, tables
from preservation.reference_fields import TRANSACTION_DATES, match_aliases, version
from qbo_migration import dollars, token
from xero_migration import ACCOUNT_TYPES
from . import document_lines, allocations

ALIASES = {
    "code": "accountcode code",
    "name": "accountname account name",
    "kind": "accounttype type",
    "jid": "journalid journalnumber journalno",
    "date": "date journaldate invoicedate billdate",
    "source": "source sourcetype",
    "ref": "reference ref",
    "number": "invoicenumber invoiceno billnumber billno",
    "debit": "debit debitusd",
    "credit": "credit creditusd",
    "party": "contact contactname",
    "due": "duedate",
    "total": "total invoicetotal billtotal",
    "open": "amountdue balancedue outstanding",
    "currency": "currency currencycode",
    "email": "email emailaddress",
    "status": "status",
    "system": "systemaccount",
}
COLUMNS = {v: k for k, variants in ALIASES.items() for v in variants.split()}


def classify(title, rows, *, custom=False, origin=None, enhanced=False, audit=False):
    for i, row in enumerate(rows[:32]):
        names = [COLUMNS.get(token(v)) for v in row]
        if custom:
            names = ["appliedTo" if token(v) in ("appliedto", "appliedtoinvoice", "appliedtobill") else k for v, k in zip(row, names)]
        if enhanced:
            extra = {"amountapplied": "allocated", "appliedamount": "allocated",
                     "creditnotenumber": "number", "creditnotedate": "date",
                     "remainingcredit": "open", "creditnotetotal": "total"}
            if enhanced == 2:
                if "jid" in names:
                    extra.update(description="memo", memo="memo", clr="clr", cleared="cleared",
                                 reconciled="reconciled", isreconciled="reconciled")
                elif "party" in names:
                    extra.update(amountpaid="amountpaid", invoiceamountpaid="amountpaid",
                                 billamountpaid="amountpaid", amountcredited="amountcredited",
                                 invoiceamountcredited="amountcredited", billamountcredited="amountcredited",
                                 fullypaidondate="fullypaidondate")
            if enhanced == 2 and "prepayment" in token(title) and "party" in names and "jid" not in names and "ref" in names and (
                    "number" not in names and "open" in names and "total" in names):
                names[names.index("ref")] = "number"
            if "jid" not in names and "party" in names:
                extra.update(type="docType", invoicetype="docType", documenttype="docType")
            if audit and "party" in names:
                from preservation.directory import CONTACT_FIELDS
                extra["contactid"] = "contactId"
                if "jid" not in names:
                    extra.update(CONTACT_FIELDS)
            if audit == 2 and "jid" in names:
                extra.update(targetid="targetId", invoiceid="targetId", billid="targetId", appliedtoid="targetId",
                             contactid="contactId")
            names = [extra.get(token(v), k) for v, k in zip(row, names)]
        if custom in (3, 4) and "party" in names and "number" in names and "jid" not in names:
            names = [document_lines.COLUMNS.get(token(v), k) for v, k in zip(row, names)]
            if audit == 2:
                names = [{"discountamount":"DiscountAmount", "unitprice":"UnitAmount", "qty":"Quantity",
                          "totaltax":"totalTax", "taxtotal":"totalTax", "subtotal":"subTotal"}.get(token(v), k)
                         for v, k in zip(row, names)]
        if origin and origin.get("layout"):
            item_keys = {"itemcode":"sku", "itemname":"item", "salesunitprice":"price",
                         "salesaccount":"income", "salesaccountcode":"income",
                         "salesdescription":"description", "inventoryassetaccount":"asset",
                         "istrackedasinventory":"tracked", "issold":"sold", "itemid":"itemId"}
            headings = [token(v) for v in row]
            if (version(origin) >= 10 and "itemcode" not in headings
                    and "jid" not in names and "party" not in names):
                aliases = match_aliases(origin)
                # One heading identifies the table. Shared evidence checks all
                # aliases, including any other code column, before using a row.
                code = next((k for k in headings if aliases.get(k) == "SKU"), None)
                if code:
                    item_keys[code] = "sku"
            if any(item_keys.get(k) == "sku" for k in headings) and any(
                    k in ("salesaccount","salesaccountcode","salesunitprice") for k in headings):
                if audit:
                    item_keys.update(salestaxrate="salesTax", salestaxtype="salesTax", taxable="salesTax")
                names = [item_keys.get(token(v), k) for v,k in zip(row,names)]
            if "contact" in token(title) and "number" not in names and "jid" not in names:
                names = [{"iscustomer":"customerFlag","issupplier":"supplierFlag"}.get(token(v), k)
                         for v,k in zip(row,names)]
        typed_bill = False
        if (origin or {}).get("connectionVersion") and ("party" in names or "allocated" in names):
            from preservation.connections import reference_headings
            typed_bill = "Bill number" in reference_headings(row, names, xero=True, origin=origin)
        if ((origin or {}).get("strict") == 2 and "number" in names
                and "party" in names and "jid" not in names):
            from preservation.financial_columns import document_headings
            document_headings(row, names, xero=True)
        if ((origin or {}).get("connectionVersion") and "jid" in names and "allocated" in names
                and "appliedTo" not in names and "number" in names and "debit" not in names):
            names[names.index("number")] = "appliedTo"
        if version(origin) >= 3 and ("jid" in names or "party" in names):
            names = ["date" if token(v) in TRANSACTION_DATES else k for v, k in zip(row, names)]
        fields = set(names)
        hints = token(title + " " + " ".join(" ".join(r) for r in rows[:i]))
        if {"jid", "date", "debit", "credit"} <= fields:
            kind = "Journal"
        elif enhanced and {"jid", "appliedTo", "allocated"} <= fields:
            kind = "Allocations"
        elif {"debit", "credit"} <= fields and "trialbalance" in hints:
            kind = "TrialBalance"
        elif "sku" in fields and ("price" in fields or "income" in fields):
            kind = "Items"
        elif {"code", "name", "kind"} <= fields:
            kind = "Accounts"
        elif {"number", "party", "date", "total", "open"} <= fields:
            bill_header = custom in (3, 4) and any(token(v) in ("billnumber", "billno") for v in row)
            kind = "Bills" if "bill" in hints or "payable" in hints or bill_header or typed_bill or (enhanced == 2 and "supplierprepayment" in hints) else "Invoices"
        elif "party" in fields and ("email" in fields or audit) and "contact" in hints:
            kind = "Contacts"
        else:
            continue
        from preservation.financial_columns import date_columns, merge_dates
        dates = date_columns(names, row, origin)
        require(
            not any(names.count(k) > 1 for k in fields if k and not (k == "date" and dates)),
            title + " has repeated columns. Export a single period.",
        )
        require(
            (origin or {}).get("strict") or not any("cash basis" in str(r).casefold() for r in rows),
            "Use accrual reports from Xero.",
        )
        from preservation.manual import custom_columns, collect, tracking_columns, tracking_values
        if origin:
            origin["header"] = i
        columns, pairs = {}, []
        if (custom and kind in ("Invoices", "Bills")) or (
            custom == 4 and kind in ("Contacts", "Accounts", "Journal", "Items")
        ):
            pairs = list(tracking_columns(row, with_ids=custom in (3, 4))) if custom in (2, 3, 4) else []
            known = set(COLUMNS) | {
                "description", "quantity", "unitamount", "discount", "inventoryitemcode",
                "taxtype", "taxamount", "lineamount", "amountpaid", "invoicetype",
                "brandingtheme", "fullypaidondate", "senttocontact", "currencyrate",
                "invoiceid", "contactid", "lineitemid", "appliedto", "appliedtoinvoice",
                "appliedtobill", "taxexclusive", "taxinclusive",
            }
            if custom in (3, 4):
                known.update(document_lines.COLUMNS)
                if audit == 2:
                    known.update({"discountamount", "unitprice", "qty"})
                known.update({"invoiceamountpaid", "billamountpaid", "amountcredited", "taxtotal",
                              "totaltax", "subtotal", "poaddressline1", "poaddressline2",
                              "poaddressline3", "poaddressline4", "pocity", "poregion",
                              "popostalcode", "pocountry"})
            if custom == 4:
                known.update({"phone", "mobile", "firstname", "lastname", "contactnumber",
                              "description", "journaltype", "accountclass", "taxrate", "reportingcode"})
            if enhanced:
                known.update(extra)
            if kind=="Items":
                known.update(item_keys)
            known.update(token(row[i]) for pair in pairs for i in pair.values())
            if (origin or {}).get("strict") == 2:
                from preservation.financial_columns import controls
                known.update(controls(kind))
                if kind == "Contacts":
                    known.discard("companyname")
            columns = custom_columns(row, discover=custom in (2, 3, 4), known=known)
        if origin and origin.get("layout"):
            origin["customColumns"] = [list(pair) for pair in columns.items()]
        result = []
        totals = []
        for n, values in enumerate(rows[i + 1 :], i + 2):
            if not any(values):
                continue
            at = f"{title} row {n}"
            require(not any(values[len(names) :]), at + " extends past the header.")
            cells = merge_dates(dates, values, origin, at)
            r = {k: v for k, v in zip(names, cells) if v and k}
            if origin and origin.get("layout") and kind in ("Accounts","Contacts","Items"):
                from preservation.mapping import source_keys
                r["_keys"] = source_keys(row, values)
            first = next(v for v in values if v)
            if (kind == "TrialBalance" and (origin or {}).get("strict") == 2
                    and (r.get("code") or r.get("name") or first).casefold() in {"total", "grand total"}):
                if "debit" in r or "credit" in r:
                    totals.append((r, at))
                continue
            if (
                (audit != 2 or kind == "TrialBalance")
                and not r.get("date")
                and not r.get("jid")
                and not r.get("code")
                and (first.lower() == "total" or first.lower().startswith("total for "))
            ):
                continue
            if not r and kind == "TrialBalance":
                continue
            require(
                r.get("currency", "USD").upper() == "USD",
                at + " uses another currency.",
            )
            extras = collect(columns, values)
            tracking = tracking_values(pairs, values, extras, at)
            if custom in (3, 4) and tracking:
                r["_tracking"] = tracking
            if extras:
                r["_custom"] = extras
            r["_at"] = at
            result.append(r)
        if totals:
            from preservation.financial_columns import check_total
            dr, cr = (sum(amount(r.get(k, "")) for r in result) for k in ("debit", "credit"))
            for footer, at in totals:
                check_total(footer, dr, cr, at)
        return kind, result
    return "Archive only", []


def read(blobs, *, custom=False, date_order="MDY", source=None):
    from preservation.intake import read_reports

    groups = {}

    def parse(title, rows, origin):
        return classify(title, rows, custom=custom, origin=origin,
                        enhanced=(source or {}).get("importChecks"), audit=(source or {}).get("manualAudit"))

    def accept(kind, records, rows, index):
        require(kind not in groups or (custom in (3, 4) and kind in ("Invoices", "Bills", "Allocations", "BankReconciliation")),
                "Duplicate Xero report. Supply one " + kind + " file.")
        if custom in (3, 4) and kind in ("Invoices", "Bills"):
            for record in records:
                record["_batch"] = index

    return read_reports(blobs, source, groups, classify=parse, accept=accept,
                        custom=custom, date_order=date_order, xero=True)


def identify(name):
    return sha256(name.encode()).hexdigest()[:24]


def net(row):
    d, c = amount(row.get("debit", "")), amount(row.get("credit", ""))
    require(
        d >= 0 and c >= 0 and not (d and c), row["_at"] + " needs one debit or credit."
    )
    return d - c


def find_account(row, accounts, names):
    uid = (
        accounts.get(row.get("code")) if row.get("code") else names.get(row.get("name"))
    )
    require(
        uid and (not row.get("name") or names.get(row["name"]) == uid),
        row["_at"] + " does not match the chart of accounts.",
    )
    return uid


def match_trial(groups, accounts, movement):
    rows = groups.get("TrialBalance")
    require(rows, "Add the closing Xero Trial Balance with debit and credit columns.")
    codes = {a["Code"]: k for k, a in accounts.items() if a.get("Code")}
    names = {a["Name"]: k for k, a in accounts.items()}
    seen = set()
    reported = {}
    for row in rows:
        if not row.get("debit") and not row.get("credit") and not row.get("code"):
            continue
        uid = find_account(row, codes, names)
        require(uid not in seen, row["_at"] + " repeats an account.")
        seen.add(uid)
        name = accounts[uid]["Name"]
        reported[name] = net(row)
    if "_closing" in groups:
        from preservation.integrity import trial
        movement = trial(*groups["_closing"], movement, reported, evidence=groups)
    for name, value in reported.items():
        require(
            value == movement.get(name, 0),
            "Trial Balance differs for "
            + name
            + ". Check dates and export the full journal.",
        )
    for name, value in movement.items():
        require(
            not value or names[name] in seen, "Trial Balance is missing " + name + "."
        )
    require(seen, "No trial balance rows to check.")


def build(groups, tenant):
    from preservation.evidence import check_inventory
    check_inventory(groups)
    require(
        groups.get("Accounts"),
        "Add the Xero Chart of Accounts with Code, Name and Type.",
    )
    require(
        groups.get("Journal"),
        "Add the Journal report with Journal ID, Date, Account Code, Debit and Credit.",
    )
    require(groups.get("TrialBalance"), "Add the closing Trial Balance.")
    codes, names, chart = {}, {}, []
    aliases = {token(k): k for k in ACCOUNT_TYPES}
    aliases.update(
        currentasset="CURRENT",
        fixedasset="FIXED",
        noncurrentasset="NONCURRENT",
        currentliability="CURRLIAB",
        noncurrentliability="TERMLIAB",
        directcosts="DIRECTCOSTS",
        overhead="OVERHEADS",
        depreciation="DEPRECIATN",
        expenses="EXPENSE",
    )
    for row in groups["Accounts"]:
        code, name = row.get("code"), row.get("name")
        require(
            name and name not in names and (not code or code not in codes),
            row["_at"] + " needs a unique account name and code.",
        )
        uid = "a" + identify(code or name)
        if code:
            codes[code] = uid
        names[name] = uid
        typ = aliases.get(token(row.get("kind", "")))
        require(typ, row["_at"] + " has an unsupported account type.")
        system = row.get("system") or {
            "accountsreceivable": "DEBTORS",
            "accountspayable": "CREDITORS",
        }.get(token(name), "")
        chart.append(
            dict(AccountID=uid, Name=name, Code=code, Type=typ, SystemAccount=system)
        )

        if row.get("_inactive"):
            chart[-1]["Status"] = "ARCHIVED"
        if row.get("_keys"):
            chart[-1]["SourceKeys"] = row["_keys"]
        if row.get("_custom"):
            chart[-1]["CustomField"] = document_lines.fields(row, tenant)

    products = {}
    item_ids = set()
    for row in groups.get("Items", []):
        sku = row.get("sku")
        require(sku and sku not in products, row["_at"]+" needs a unique item code.")
        product = dict(ItemID=row.get("itemId") or "i"+identify(sku), Code=sku,
            Name=row.get("item") or row.get("name") or sku, Description=row.get("description",""),
            IsTrackedAsInventory=bool(row.get("asset")) or token(row.get("tracked","")) in ("yes","true","1"),
            IsSold=not row.get("_inactive") and token(row.get("sold","")) not in ("no","false","0"),
            SalesDetails=dict(AccountCode=row.get("income",""),UnitPrice=row.get("price","")))
        if row.get("salesTax"):
            from preservation.directory import taxable
            product["SalesDetails"].update(TaxType=row["salesTax"], Taxable=taxable(row["salesTax"], row["_at"]))
        if row.get("_custom"):
            product["CustomField"] = document_lines.fields(row,tenant)
        if tenant.get("manualAudit") == 2:
            if product["IsSold"] and not product["IsTrackedAsInventory"]:
                from preservation.line_evidence import product_rate
                product["SalesDetails"]["UnitPrice"] = product_rate(row.get("price"), row["_at"])
            require(product["ItemID"] not in item_ids, row["_at"] + " reuses a product ID.")
            item_ids.add(product["ItemID"])
        products[sku] = product

    contacts, docs, payments, journals = {}, {}, [], {}
    summaries = {}

    audit = tenant.get("manualAudit")
    if audit:
        from preservation.directory import contact_details, enrich_contact
        details, source_ids = contact_details(groups)

    if audit == 2:
        names_by_id = {v: k for k, v in source_ids.items()}
        for row in groups.get("Allocations", []):
            if row.get("contactId") and not row.get("party"):
                require(row["contactId"] in names_by_id, row["_at"] + " needs a known allocation contact ID.")
                row["party"] = names_by_id[row["contactId"]]

    def contact(row):
        party = row.get("party")
        require(party, row["_at"] + " needs a contact.")
        uid = "c" + identify(party)
        c = contacts.setdefault(uid, dict(ContactID=uid, Name=party))
        if audit:
            enrich_contact(c, details.get(party, {}))
            if source_ids.get(party):
                c.setdefault("SourceKeys", [("Contact ID", source_ids[party])])
        return c

    listed = set()
    for row in groups.get("Contacts", []):
        c = contact(row)
        require(c["ContactID"] not in listed, row["_at"] + " repeats a contact.")
        listed.add(c["ContactID"])
        if row.get("_inactive"):
            c["ContactStatus"] = "ARCHIVED"
        if row.get("_keys"):
            c["SourceKeys"] = row["_keys"]
        for field, role in (("customerFlag","IsCustomer"),("supplierFlag","IsSupplier")):
            if token(row.get(field,"")) in ("yes","true","1"):
                c[role] = True
        c.setdefault("EmailAddress", row.get("email", ""))
        if row.get("_custom"):
            c["CustomField"] = document_lines.fields(row, tenant)
    document_ids = set()
    for key, typ in (("Invoices", "ACCREC"), ("Bills", "ACCPAY")):
        records = groups.get(key, [])
        if tenant.get("manualFields") in (3, 4):
            records = document_lines.documents(records, audit=audit)
        for row in records:
            credit = None
            if tenant.get("importChecks"):
                label = token(row.get("docType", ""))
                if label in allocations.CREDIT_SOURCES:
                    side, credit = allocations.CREDIT_SOURCES[label]
                    require(side == typ, row["_at"] + " is on the wrong side of the book.")
                else:
                    credit = allocations.CREDIT_TYPES.get(label)
                if not credit and amount(row.get("total", "")) < 0:
                    credit = "Credit"
            require(
                row.get("number")
                and row.get("date")
                and (row.get("due") or credit)
                and row.get("total")
                and row.get("open"),
                row["_at"] + " needs a complete document summary.",
            )
            c = contact(row)
            if row.get("contactId") and "mapping" in tenant:
                pair = ("Contact ID",row["contactId"])
                if pair not in c.setdefault("SourceKeys",[]):
                    c["SourceKeys"].append(pair)
            c["IsCustomer" if typ == "ACCREC" else "IsSupplier"] = True
            k = (typ, c["Name"], row["number"])
            require(
                k not in docs,
                row["_at"] + " repeats a document. Use one summary row per document.",
            )
            total, due = amount(row["total"]), amount(row["open"])
            if credit:
                require(total != 0 and (due == 0 or (total < 0) == (due < 0)),
                        row["_at"] + " has inconsistent credit signs.")
                total, due = abs(total), abs(due)
            statuses = {"paid", "authorised", "authorized", "awaitingpayment", "awaitingpaymentoverdue"}
            if tenant.get("importChecks") == 2:
                statuses.update(("partiallypaid", "unpaid", "overdue", "open"))
            require(
                0 <= due <= total
                and total > 0
                and token(row.get("status", "authorised")) in statuses,
                row["_at"] + " requires an approved invoice or bill in USD.",
            )
            docs[k] = dict(
                InvoiceID="d" + identify(json_key(k)),
                InvoiceNumber=row["number"],
                Type=typ,
                Contact=dict(ContactID=c["ContactID"]),
                CurrencyCode="USD",
                Total=dollars(total),
                AmountDue=dollars(due),
                Date=day(row["date"]),
                DueDate=day(row.get("due") or row["date"]),
                Status="PAID" if not due else "AUTHORISED",
            )
            if tenant.get("importChecks") == 2:
                summaries[docs[k]["InvoiceID"]] = row
            if credit:
                docs[k]["CreditType"] = credit
            if row.get("_lines"):
                docs[k]["LineItems"] = document_lines.source_lines(row["_lines"], tenant)
                if audit == 2 and products:
                    for line in docs[k]["LineItems"]:
                        if code := line.get("ItemCode"):
                            require(code in products, row["_at"] + " references missing product code " + code
                                    + ". Include the product in Items or review the code.")
                            line["SourceItemID"] = products[code]["ItemID"]
            if row.get("documentId"):
                if audit == 2:
                    require(row["documentId"] not in document_ids, row["_at"] + " reuses a document ID across reports.")
                    document_ids.add(row["documentId"])
                docs[k]["SourceInvoiceID"] = row["documentId"]
            if row.get("_custom"):
                docs[k]["CustomField"] = document_lines.fields(row, tenant)
                if row.get("_tracking"):
                    docs[k]["Tracking"] = row["_tracking"]
    if groups.get("_references"):
        from preservation.report_fields import connect
        targets = {}
        for (typ, _, _), doc in docs.items():
            if uid := doc.get("SourceInvoiceID"):
                targets["Invoice" if typ == "ACCREC" else "Bill", uid] = doc
        connect(groups, tenant, targets)
    from preservation.connections import journal_number
    batches = defaultdict(list)
    for row in groups["Journal"]:
        num = journal_number(row.get("jid", ""))
        require(num is not None, row["_at"] + " needs a numeric Journal ID on every row.")
        batches[num].append(row)
    by_id = {account["AccountID"]: account for account in chart}
    supplied = allocations.allocations(groups)
    enhanced = tenant.get("importChecks")
    payment_ids = {}
    for num, rows in batches.items():

        def same(field):
            values = {r[field] for r in rows if r.get(field)}
            require(len(values) <= 1, f"Journal {num} has inconsistent {field} values.")
            return next(iter(values), "")

        date = day(same("date"))
        source = token(same("source"))
        typ = {
            "receivableinvoice": "ACCREC",
            "salesinvoice": "ACCREC",
            "accrec": "ACCREC",
            "payableinvoice": "ACCPAY",
            "bill": "ACCPAY",
            "accpay": "ACCPAY",
            "receivablepayment": "ACCRECPAYMENT",
            "accrecpayment": "ACCRECPAYMENT",
            "payablepayment": "ACCPAYPAYMENT",
            "accpaypayment": "ACCPAYPAYMENT",
        }.get(source)
        split = enhanced and typ and typ.endswith("PAYMENT")
        ref = "" if split else same("number") or same("ref")
        uid = "j" + str(num)
        lines = []
        for row in rows:
            aid = find_account(row, codes, names)
            value = net(row)
            require(value, row["_at"] + " needs a posting amount.")
            lines.append(dict(AccountID=aid, NetAmount=dollars(value)))
            if enhanced == 2 and row.get("memo"):
                lines[-1]["Description"] = row["memo"]
            if row.get("_custom"):
                lines[-1]["CustomField"] = document_lines.fields(row, tenant)
        require(
            sum(amount(v["NetAmount"]) for v in lines) == 0,
            f"Journal {num} does not balance.",
        )
        advance = {}
        if enhanced == 2 and source == "prepayment":
            bank = sum(amount(l["NetAmount"]) for l in lines if by_id[l["AccountID"]]["Type"] == "BANK")
            require(bank, f"Journal {num} needs a bank posting for this prepayment.")
            source = ("payable" if bank < 0 else "receivable") + source
        if enhanced and source in allocations.CREDIT_TYPES:
            systems = {by_id[line["AccountID"]]["SystemAccount"] for line in lines}
            matches = [prefix for system, prefix in (("DEBTORS", "receivable"), ("CREDITORS", "payable"))
                       if system in systems]
            require(len(matches) == 1, f"Journal {num} needs a single receivable or payable credit account.")
            source = matches[0] + source
        if split:
            allocations_for_payment = supplied.pop(num, [])
            pay = allocations.payment(num, typ, same("party"), date, rows, lines,
                                      by_id, docs, allocations_for_payment)
            if tenant.get("connectionVersion"):
                from preservation.connections import payment_source
                payment_source(pay, [*rows, *allocations_for_payment], payment_ids)
            uid, ref = pay["PaymentID"], pay["Reference"]
            payments.append(pay)
        elif enhanced and source in allocations.CREDIT_SOURCES:
            typ, label = allocations.CREDIT_SOURCES[source]
            if enhanced == 2 and label == "Prepayment" and not any(
                    by_id[l["AccountID"]]["SystemAccount"] in ("DEBTORS", "CREDITORS") for l in lines):
                advance = allocations.advance(num, typ, same("party"), ref, date, rows, lines,
                                              by_id, docs, contact, supplied.pop(num, []))
                typ = None
            else:
                uid = allocations.credit(num, typ, label, same("party"), ref, date, docs,
                                         rows, lines, by_id, supplied.pop(num, []), contact)
        elif typ:
            if typ.endswith("PAYMENT") and (target := same("appliedTo")):
                require(not same("number") or same("number") == target,
                        f"Journal {num} has conflicting payment targets.")
                ref = target
            doc = docs.get((typ.removesuffix("PAYMENT"), same("party"), ref))
            require(
                doc,
                f"Journal {num} needs a matching invoice or bill by contact and document number. Check {ref}.",
            )
            require(not doc.get("CreditType"), f"Journal {num} needs a credit source type.")
            if audit == 2 and same("targetId"):
                require(same("targetId") == doc.get("SourceInvoiceID"),
                        f"Journal {num} has a conflicting source document ID.")
            uid = doc["InvoiceID"]
            if typ.endswith("PAYMENT"):
                uid = "p" + str(num)
                payments.append(
                    dict(
                        PaymentID=uid,
                        PaymentType=typ,
                        Status="AUTHORISED",
                        Invoice=dict(InvoiceID=doc["InvoiceID"]),
                        Date=date,
                        Reference=same("ref") if same("appliedTo") and same("ref") else ref,
                        Amount=dollars(
                            sum(max(amount(v["NetAmount"]), 0) for v in lines)
                        ),
                    )
                )
        else:
            require(
                source
                in (
                    "",
                    "manualjournal",
                    "spendmoney",
                    "receivemoney",
                    "banktransfer",
                    "manjournal",
                ),
                f"Journal {num} has an unsupported source. Keep its original or use a connected export.",
            )
        journals[num] = dict(
            JournalNumber=num,
            JournalID="j" + str(num),
            JournalDate=date,
            SourceID=uid,
            SourceType=typ or "MANJOURNAL",
            Reference=ref,
            JournalLines=lines,
            **advance,
        )
        if version(tenant) >= 11 and source in ("spendmoney", "receivemoney"):
            # A manual journal and a cash transaction can have identical postings.
            journals[num]["CashSource"] = source
        if enhanced == 2 and source in ("spendmoney", "receivemoney") and same("party"):
            c = contact(rows[0] | {"party": same("party")})
            c["IsSupplier" if source == "spendmoney" else "IsCustomer"] = True
            journals[num]["Counterparty"] = ["Vendor" if source == "spendmoney" else "Customer", c["ContactID"]]
    if enhanced == 2:
        from collections import Counter
        from preservation.integrity import bounds, report_window, settlement, xero_history
        end = bounds(groups, tenant, [j["JournalDate"] for j in journals.values()])
        xero_history(journals, docs)
        paid, credited = Counter(), Counter()
        final_dates = {}
        if audit:
            from preservation.integrity import chronology
            from .document_lines import verify_accounts
            for entry in journals.values():
                if entry["SourceType"] in ("ACCREC", "ACCPAY") and entry["SourceID"] in summaries:
                    row = summaries[entry["SourceID"]]
                    verify_accounts(docs[entry["SourceType"], row["party"], row["number"]], entry, by_id, row["_at"], revised=audit == 2,
                                    summary=row if tenant.get("evidenceVersion") else None)
            for owner in [*payments, *docs.values()]:
                for part in owner.get("Allocations", []):
                    key = part["InvoiceID"]
                    final_dates[key] = max(final_dates.get(key, ""), part.get("Date") or owner["Date"])
        for payment in payments:
            for part in payment["Allocations"]:
                paid[part["InvoiceID"]] += amount(part["Amount"])
        for doc in docs.values():
            for part in doc.get("Allocations", []):
                credited[part["InvoiceID"]] += amount(part["Amount"])
        for doc in docs.values():
            key = doc["InvoiceID"]
            if key in summaries:
                row = summaries[key]
                credit = doc.get("CreditType")
                if audit:
                    chronology(row, doc["Date"], end, row["_at"], final_dates.get(key))
                settlement(row, amount(doc["Total"]), amount(doc["AmountDue"]), row["_at"],
                           paid=None if credit else paid[key], credited=None if credit else credited[key])
    if enhanced:
        from preservation.periods import compare
        from xero_migration import account_type
        from qbo_migration import ROLES
        roles = {a["Name"]: ROLES[account_type(a)] for a in chart}
        if enhanced == 2:
            postings = [(j["JournalDate"], by_id[line["AccountID"]]["Name"], amount(line["NetAmount"]))
                        for j in journals.values() for line in j["JournalLines"]]
            retained = [a["Name"] for a in chart if token(a.get("SystemAccount") or "") == "retainedearnings"]
            if len(retained) == 1:
                tenant = dict(tenant, _retained=retained[0])
            groups["_closing"] = tenant, end, roles, postings
            from preservation.bank_history import restore
            restore(groups.get("BankReconciliation", []), report_window(groups, tenant), (
                (j["JournalID"], j["JournalDate"], j.get("Reference") or str(n), j,
                 [(by_id[line["AccountID"]]["Name"], amount(line["NetAmount"]), row)
                  for line, row in zip(j["JournalLines"], batches[n], strict=True)])
                for n, j in journals.items()), roles)
        groups["_periodChecks"] = compare(groups, tenant, roles, (
            (j["JournalDate"], by_id[line["AccountID"]]["Name"], amount(line["NetAmount"]))
            for j in journals.values() for line in j["JournalLines"]))
        groups["_allocations"] = dict(
            splitPayments=sum(len(p.get("Allocations", [])) > 1 for p in payments),
            credits=sum(bool(d.get("CreditType")) for d in docs.values()),
            creditApplications=sum(len(d.get("Allocations", [])) for d in docs.values()))
    require(not supplied, f"Unmatched allocation journal IDs {sorted(supplied)[:5]}.")
    if "mapping" in tenant:
        from preservation.record_matching import link, xero_directory
        link(groups, tenant, xero_directory(chart, contacts, docs, payments, journals, products, tenant.get("connectionVersion")),
             journal_rows=((journals[n]["JournalID"], rows) for n, rows in batches.items()))
    return dict(
        organisations=[
            dict(
                OrganisationID=tenant["tenantId"],
                Name=tenant["tenantName"],
                BaseCurrency="USD",
            )
        ],
        accounts=chart,
        items=list(products.values()),
        contacts=list(contacts.values()),
        invoices=[d for d in docs.values() if not d.get("BankAdvance")],
        payments=payments,
        journals=list(journals.values()),
    )


def json_key(key):
    import json

    return json.dumps(key, separators=(",", ":"))
