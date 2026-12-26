"""Reproducible paired manual exports. Expected cents come from the company model."""
import csv
import io
import random
import re
from datetime import date, timedelta

import qbo_files
import xero_files
from preservation.test_import_audit import roundtrip
from preservation.test_migration_checks import add
from . import mutations


def money(value):
    return f"{value // 100}.{value % 100:02d}"


# Reject only the intended class of failure. Parser crashes are always failures.
FAULTS = {
    **mutations.FAULTS,
    "clean": None,
    "clean_evidence": None,
    "clean_header_change": None,
    "trial": "trial|disagrees",
    "missing": "trial|ledger|balance|period",
    "date": "due date",
    "duplicate": "duplicate|repeat|overlap|reuses|line amount|lineamount",
    "broken": "invalid amount|decimal|precision|cents|amount",
    "allocation": "allocat|payment|balance|open amount|applied|paid",
    "clean_shuffled": None,
    "clean_bundle": None,
    "clean_pending": None,
    "clean_links": None,
    "clean_history": None,
    "clean_products": None,
    "clean_lines": None,
    "wrong_id": "conflicting (payment references|allocation target ID)",
    "wrong_unit": "quantity, unit price|line amount and tax disagree",
    "wrong_tax": "tax (posted|differs)",
    "duplicate_statement": "repeats or contradicts",
}


COMBINED = {"clean_shuffled", "clean_bundle", "clean_pending", "clean_evidence", "clean_header_change"}


def generate(provider, seed, fault):
    rng = random.Random(seed)
    x = provider is xero_files
    # Exercise independent features together across both providers. Use a
    # separate PRNG so making a new permutation never changes the company.
    mix = random.Random(seed ^ 0xB00C)
    combined = fault in COMBINED or fault in mutations.FAULTS
    with_products = combined or fault == "clean_products"
    with_history = combined or fault in ("clean_history", "duplicate_statement")
    with_links = combined or fault in ("clean_links", "wrong_id", "clean_lines")
    year = rng.randrange(2020, 2027)
    name = f"Audit {seed}"
    p = dict(company=name, companyId=str(seed + 1000), confirmed=True, files=[],
             through=f"{year}-12-31", **{"from": f"{year}-01-01"})
    if not x:
        p["companyType"] = "sandbox"

    def report(label, rows):
        stream = io.StringIO()
        csv.writer(stream, lineterminator=rng.choice(["\r\n", "\n"])).writerows(rows)
        add(p, label + ".csv", stream.getvalue())

    chart = [("100","Checking","Bank","Bank"), ("110","Accounts Receivable","Current Asset","Accounts Receivable"),
             ("400","Services","Revenue","Income"), ("200","Accounts Payable","Current Liability","Accounts Payable"),
             ("500","Fees","Expense","Expense")]
    report("Chart of Accounts" if x else "Account List", [["Code","Name","Type"], *[a[:3] for a in chart]] if x else
           [["Account","Type"], *[(a[1],a[3]) for a in chart]])
    names = {code:label for code,label,*_ in chart}
    journal = [["Journal ID","Date","Source","Contact","Reference","Account Code","Debit","Credit"]] if x else [
        ["Transaction ID","Date","Transaction Type","Name","Num","Account","Debit","Credit"]]
    docs = [["ContactName","InvoiceNumber","InvoiceDate","DueDate","Total","AmountDue","LineAmount","AccountCode","ContactID"]]
    bills = [docs[0].copy()]
    payments = [["Payment No","Applied To","Amount Applied"]]
    opened = [["Num","Amount","Open Balance","Amount Paid","Due Date"]]
    contacts = [["ContactName" if x else "Customer","Email","Phone","POAddressLine1" if x else "Address", "Custom Field: Route"]]
    expected = {}
    gross = cash = expenses = 0
    count = rng.randint(1, 5)
    for i in range(count):
        amount = rng.choice([2, 101, 99999, rng.randint(3, 99999999)])
        paid = rng.randint(1, amount - 1)
        cost = rng.randint(1, 1000000)
        issued = date(year, rng.randint(1,11), rng.randint(1,27))
        due = issued + timedelta(days=rng.choice([0, 7, 14, 30, 60]))
        client = rng.choice(["Sáez", "Zen, LLC", "O'Neil", "North & Co"]) + f" {i}"
        if with_products and i == 0:
            client = rng.choice(["Total", "Total for Less", "Total for Services"])
        phone = f"00{seed:08}{i}"
        contacts.append([client, f"test{i}@example.com", phone, f"{i} Audit St", f"000{i}"])
        inv, ref, bill = f"INV-{i:04}", f"R-{i:04}", f"B-{i:04}"
        gross += amount
        cash += paid
        expenses += cost
        for j, (kind, label, number, debit, credit, value) in enumerate([
                ("Receivable Invoice","Invoice",inv,"110","400",amount),
                ("Receivable Payment","Payment",inv if x else ref,"100","110",paid),
                ("Payable Invoice","Bill",bill,"500","200",cost)]):
            ident = 3*i+j+1
            for code, dr, cr in ((debit,money(value),""),(credit,"",money(value))):
                journal.append([ident if x else f"T{ident}",issued,kind if x else label,client,number,
                                code if x else names[code],dr,cr])
        docs.append([client,inv,issued,due,money(amount),money(amount-paid),money(amount),"400",phone])
        bills.append([client,bill,issued,due,money(cost),money(cost),money(cost),"500",phone])
        payments.append([ref,inv,money(paid)])
        opened.append([inv,money(amount),money(amount-paid),money(paid),due])
        expected[inv] = (client,phone,str(issued),str(due),amount,paid,bill,cost,ref)
    totals = {"Checking":cash,"Accounts Receivable":gross-cash,"Services":-gross,
              "Accounts Payable":-expenses,"Fees":expenses}
    if fault == "clean":
        for offset, (source, ref, debit, credit) in enumerate((
            ("Spend Money" if x else "Expense", "EXP-CASH", "500", "100"),
            ("Receive Money" if x else "Sales Receipt", "SR-CASH", "100", "400"),
        ), 1):
            value = rng.randint(1, 100000)
            ident = count * 3 + offset
            for account, delta in ((debit, value), (credit, -value)):
                totals[names[account]] += delta
                journal.append([ident if x else f"T{ident}", issued, source, client, ref,
                                account if x else names[account], money(value) if delta > 0 else "",
                                money(value) if delta < 0 else ""])
    trial = [["Account Code" if x else "Account","Debit","Credit"]]
    for code, label in names.items():
        value = totals[label]
        trial.append([code if x else label, money(value) if value>0 else "",money(-value) if value<0 else ""])
    if fault == "trial":
        trial[1][1] = money(cash+1)
    elif fault == "date":
        (docs if x else opened)[1][3 if x else 4] = f"{year-1}-01-01"
    elif fault == "duplicate":
        (docs if x else opened).append((docs if x else opened)[1])
    elif fault == "broken":
        journal[1][-2] = "12.3.4"
    elif fault == "allocation":
        if x:
            docs[1][5] = docs[1][4]
        else:
            payments[1][2] = "0.00"
    # Generate clean and corrupted versions of the same evidence. Each row
    # references the source model rather than another imported record.
    if with_links:
        docs[0].append("InvoiceID")
        bills[0].append("BillID")
        if fault == "clean_links":
            for batch in (docs, bills):
                for row in batch:
                    del row[6:8]  # summary-only exports must retain source IDs too
        allocations = [["Journal ID", "Applied To", "Amount Applied", "Target ID", "ContactName"]]
        payments[0].extend(["Payment ID", "Target ID", "Customer", "Date"])
        for i, (inv, (client, _, issued, _, _, paid, bill, _, _)) in enumerate(expected.items()):
            docs[i+1].append(f"00I{i}")
            bills[i+1].append(f"00B{i}")
            allocations.append([3*i+2, inv, money(paid), f"00I{i}", client])
            payments[i+1].extend([f"T{3*i+2}", f"T{3*i+1}", client, issued])
        if fault == "wrong_id":
            allocations[1][3] = "00B0"
            payments[1][1] = "INV-9999"
        if x:
            report("Allocations", allocations)

    if combined or fault in ("clean_lines", "wrong_unit"):
        lines = docs if x else opened
        lines[0].extend(["Quantity", "UnitAmount", "DiscountRate"])
        for row in lines[1:]:
            gross_value = row[4 if x else 1]
            qty, discount = mix.choice([("2", "50"), ("4", "75"), ("1", "0")])
            row.extend([qty, gross_value, discount])
        if fault == "wrong_unit":
            lines[1][-3] = "10"
    if fault == "wrong_tax":
        # Same debit, credit, and trial totals, but tax was assigned to Fees.
        first = expected["INV-0000"][4]
        journal[2][-1] = money(first-1)
        journal.insert(2, journal[2][:5]+["500" if x else "Fees", "", "0.01"])
        trial[3][-1] = money(gross-1)
        trial[5][1] = money(expenses-1)
        if x:
            docs[0].append("TaxAmount")
            docs[1][6] = money(first-1)
            docs[1].append("0.01")
        else:
            opened[0].append("TaxAmount")
            opened[1].append("0.01")

    if with_history:
        rows = [["Date", "Reference", "Account", "Cleared", "Statement ending balance", "Statement Date"]]
        for inv, (_, _, issued, _, _, paid, _, _, ref) in expected.items():
            for flag, balance, end in (("No", "0", "11-30"), ("Yes", money(cash), "12-31")):
                rows.append([issued, inv if x else ref, "Checking", flag, balance, f"{year}-{end}"])
        if fault == "clean_evidence":
            bank = {inv if x else a[-1]: a[5] for inv, a in expected.items()}
            rows[0].extend(["Debit", "Credit"])
            for row in rows[1:]:
                row.extend(["0", money(bank[row[1]])])
        if fault in ("clean_pending", "bank_clear_conflict"):
            inv = next(iter(expected))
            mutations.pending_payment(journal, rows, "100" if x else "Checking",
                                      inv if x else expected[inv][-1], money(cash - expected[inv][5]),
                                      fault == "bank_clear_conflict")
        if fault == "duplicate_statement":
            rows.append(rows[-1])
        body = rows[1:]
        rng.shuffle(body)
        report("Bank Reconciliation", [rows[0], *body])
    if with_products:
        products = [[f"00{i}", "Consult", "400", str(10+i)] if x else
                    ["Consult", "Service", "Services", str(10+i), f"00{i}"] for i in range(3)]
        rng.shuffle(products)
        if x:
            report("Items", [["ItemCode", "ItemName", "SalesAccount", "SalesUnitPrice"], *products])
            docs[0].append("ItemCode")
            for i, row in enumerate(docs[1:]):
                row.append(f"00{(i + 1) % 3}")
        else:
            report("Products and services", [["Product/Service","Type","Income Account","Sales Price","SKU"], *products])
    if combined:
        for table in (contacts, docs, bills, payments, opened, trial):
            body = table[1:]
            mix.shuffle(body)
            table[1:] = body
    if fault == "clean_evidence":
        p["dateOrder"] = "DMY"
        report("Receipt details", [["Payment reference", "Customer", "Invoice Number", "Dispatch"],
               *[[inv if x else data[-1], data[0], inv, "  " + inv + "  "] for inv, data in expected.items()]])
        contacts[0].append("Company Name")
        for row in contacts[1:]:
            row[-1] = "  " + row[-1] + "  "
            row.append(row[0] + " LLC")
        lines = docs if x else opened
        lines[0][4 if x else 1] = "Total Amount"
        lines[0][5 if x else 2] = "Amount Remaining"
        lines[0].extend(["Approval Status", "Is Paid", "Paid Amount", "Transaction Date"])
        for row in lines[1:]:
            data = expected[row[1 if x else 0]]
            row.extend(["Approved", "No", money(data[5]), date.fromisoformat(data[2]).strftime("%d %b %Y")])
        journal[0].extend(["Is Posted", "Net Amount"])
        for row in journal[1:]:
            row.extend(["Yes", row[6] or "-" + row[7]])
        trial[0].append("Closing Balance")
        for row in trial[1:]:
            row.append(row[1] or "-" + row[2])
        trial.append([mix.choice(["Total", "Grand Total"]), money(gross+expenses), money(gross+expenses), "0"])
    if fault == "clean_header_change":
        dispatch = [[inv, f"000{i}"] for i, inv in enumerate(expected)]
        mix.shuffle(dispatch)
        report("Dispatch notes", [["Invoice Number", "Route"], *dispatch])
    if fault != "missing":
        report("Trial Balance", trial)
    report("Journal", journal)
    report("Contacts" if x else "Customers", contacts)
    report("Invoices" if x else "Open Invoices", docs if x else opened)
    report("Bills" if x else "Payments", bills if x else payments)
    if fault in ("clean_shuffled", "clean_bundle"):
        rng.shuffle(p["files"])
    if fault == "clean_bundle":
        mutations.catalog_keys(p, x, seed)
    if fault in ("clean_bundle", "clean_pending"):
        mutations.statement_layout(p, money(cash))
        mutations.bundle(p, seed)
    if fault in mutations.FAULTS:
        mutations.mutate(p, x, seed, fault)
    return p, totals, expected


def compare(actual, expected, name):
    if actual != expected:
        raise AssertionError(f"{name}: expected {expected!r}, got {actual!r}")


def exercise(provider, seed, fault):
    payload, totals, expected = generate(provider, seed, fault)
    reason = FAULTS[fault]
    try:
        previous = mutations.remember_previous_heading if fault == "clean_header_change" else None
        state = roundtrip(provider, payload, before_save=previous)
    except ValueError as exc:
        if reason and re.search(reason, str(exc), re.I):
            return "rejected"
        raise
    if reason:
        raise AssertionError(f"Verified damaged export ({fault})")
    trial = {a["name"]:a["net"] for a in state["reports"]["trial"]}
    compare({k:v for k,v in trial.items() if v}, totals, "closing account balances")
    compare(state["reports"]["cash"]["closing"], totals["Checking"], "cash")
    compare(state["reports"]["bs"]["Earnings"], -totals["Services"]-totals["Fees"], "earnings")
    compare(len(state["acts"]), 3*len(expected) + (2 if fault == "clean" else 0), "transaction count")
    acts = {(a["kind"],a["ref"]):a for a in state["acts"]}
    customers = {c["id"]:c for c in state["contacts"] if c["kind"]=="Customer"}
    compare(len(customers), len(expected), "customer count")
    if fault == "clean":
        for kind, ref, value in (
            ("Sale", "SR-CASH", -totals["Services"] - sum(d[4] for d in expected.values())),
            ("Expense", "EXP-CASH", totals["Fees"] - sum(d[7] for d in expected.values())),
        ):
            act = acts[kind, ref]
            compare((act["total"], act["party"]), (value, expected[f"INV-{len(expected)-1:04}"][0]),
                    "cash transaction destination")
    pending = next(iter(expected)) if fault == "clean_pending" else None
    for inv,(party,phone,issued,due,gross,paid,bill,cost,ref) in expected.items():
        a = acts["Invoice",inv]
        customer = customers[a["contact"]]
        i = int(inv[4:])
        compare((customer["name"],customer["phone"],customer["email"],customer["address"]),
                (party,phone,f"test{i}@example.com",f"{i} Audit St"), "customer details")
        custom = [("Route", f"000{i}", False)]
        if fault == "clean_evidence":
            custom = [("Company Name", party + " LLC", False), ("Route", f"  000{i}  ", False)]
        compare(sorted((field["label"], field["value"], field["print"]) for field in customer["custom"].values()),
                custom, "custom field")
        compare((a["day"],a["due"],a["total"],a["balance"]), (issued,due,gross,gross-paid), inv)
        payment = acts["Receipt", inv if provider is xero_files else ref]
        if fault == "clean_header_change":
            dispatch = [(f["label"], f["value"], f["print"]) for row in a["detail"].get("reportRows", [])
                        for f in row["fields"].values()]
            compare(dispatch, [("Route", f"000{i}", False)], "dispatch row after header change")
        if fault == "clean_evidence":
            private = [(f["label"], f["value"], f["print"]) for row in payment["detail"]["reportRows"]
                       for f in row["fields"].values()]
            compare(private, [("Dispatch", "  " + inv + "  ", False)], "supplemental payment link")
        compare((payment["contact"],payment["total"],payment["balance"]), (a["contact"],paid,0), "payment")
        compare([(v["id"],v["amount"]) for v in a["links"]], [(payment["id"],paid)], "linked payment")
        b = acts["Bill",bill]
        compare((b["party"],b["total"],b["balance"]), (party,cost,cost), bill)
        if fault in COMBINED or fault in ("clean_links", "clean_lines"):
            for act, index, letter in ((a, 1, "I"), (b, 3, "B")):
                source_id = f"00{letter}{i}" if provider is xero_files else f"T{3*i+index}"
                compare(act["detail"].get("sourceInvoiceId"), source_id, "source document ID")
        if inv == pending:
            compare(len(payment["marked"]), 1, "cleared payment outside statement")
            compare(payment["cleared"], [], "pending payment must not be reconciled")
        elif fault in COMBINED or fault == "clean_history":
            compare(list(payment["clearedOn"].values()), [issued[:4]+"-12-31"], "clearing date")
    if fault in COMBINED or fault == "clean_history":
        compare(sorted((s["opening"], s["closing"]) for s in state["statements"]),
                [(0, 0), (0, totals["Checking"] - (expected[pending][5] if pending else 0))], "statement history")
    if fault in COMBINED or fault == "clean_products":
        from decimal import Decimal
        compare({p["sku"]:Decimal(p["rate"]) for p in state["products"]},
                {f"00{i}":10+i for i in range(3)}, "product prices by SKU")
        if fault == "clean_bundle":
            rooms = {p["sku"]: f["value"] for p in state["products"]
                     for f in p.get("custom", {}).values() if f["label"] == "Stock room"}
            compare(rooms, {f"00{i}": f"Room 00{i}" for i in range(3)}, "product ID match")
        if provider is xero_files:
            for i, inv in enumerate(expected):
                target = next(p["id"] for p in state["products"] if p["sku"] == f"00{(i+1)%3}")
                compare(acts["Invoice", inv]["detail"]["items"][0].get("product"),
                        target, "invoice product link")
    return "restored"
