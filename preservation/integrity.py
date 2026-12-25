"""Shared evidence checks for version 2 manual captures. Never change a source posting."""
import re
from collections import Counter
from datetime import date

from migration import require
from preservation.reader import amount, day
from qbo_reports import token
from .periods import period, PROFIT
from .reference_fields import CONNECTION_VERSION, version


def configure(meta, payload):
    meta["importChecks"] = 2
    meta["manualAudit"] = 2
    meta["evidenceVersion"] = 2
    meta["csvChecks"] = True
    meta["connectionVersion"] = CONNECTION_VERSION
    month = payload.get("fiscalStartMonth", meta.get("fiscalStartMonth", 1))
    require(type(month) is int and 1 <= month <= 12, "Choose the first month of the financial year.")
    meta["fiscalStartMonth"] = month
    if "tenantName" in meta and not payload.get("capture"):
        for field in ("from", "through"):
            if value := payload.get(field):
                meta[field] = value


TITLES = {"trialbalance", "journal", "journalreport", "generalledger", "accountlist",
          "chartofaccounts", "balancesheet", "profitandloss", "incomestatement",
          "openinvoices", "openinvoicesreport", "unpaidbills", "unpaidbillsreport",
          "vendorcontactlist", "customercontactlist", "employeecontactlist",
          "bankreconciliation", "bankreconciliationreport", "reconciliationreport",
          "invoices", "bills", "contacts"}


def heading(groups, meta, title, rows, kind, header):
    if (meta or {}).get("importChecks") != 2:
        return
    name = meta.get("company") or meta["tenantName"]
    if kind == "Archive only":
        if not groups.get("_statements") or groups["_statements"][-1][0] != title:
            return
        header = next((i for i, r in enumerate(rows) if len([v for v in r if v]) > 1
                       and not re.fullmatch(r"\d{4}", r[-1])), 0)
        if version(meta) >= 6:
            from .periods import columns
            balance = groups["_statements"][-1][1] == "Balance sheet"
            index, _ = columns(rows, balance, meta.get("dateOrder"), meta)
            if index is not None:
                header = index
    labels = [", ".join(v for v in r if v) for r in rows[:header] if any(r)]

    def company(label):
        actual = re.sub(r"^(company|organi[sz]ation)( name)?\s*[:,]\s*", "", label, flags=re.I)
        require(" ".join(actual.split()).casefold() == " ".join(name.split()).casefold(),
                title + " belongs to a different company. Check the exported files.")

    for i, label in enumerate(labels):
        if token(label) in TITLES or token(label) in {"usd", "accrualbasis", "alltime", "alldates"}:
            continue
        if label.casefold() == name.casefold():
            continue
        if version(meta) >= 6:
            from .evidence import check_label
            if check_label(meta, label, title):
                continue
        order = meta.get("dateOrder", "MDY")
        closing = re.match(r"^(as (of|at)|for the (month|year|period) ended)\s+", label, re.I)
        window = period(label[closing.end():] if closing else label, True, order)
        if closing:
            require(window, title + " has an unreadable closing date. Check the report date format.")
        if window:
            start, end = window
            if kind in ("Journal", "GeneralLedger", "TrialBalance", "OpenInvoices", "UnpaidBills"):
                if kind in ("Journal", "GeneralLedger") and start:
                    require(start == meta.get("from", start) and groups.setdefault("_start", start) == start,
                            title + " has a different report start date.")
                require(end == meta.get("through", end) and groups.setdefault("_end", end) == end,
                        title + " closes on " + end + ". Check the import period.")
            continue
        if re.match(r"^(company|organi[sz]ation)( name)?\s*[:,]", label, re.I) or (
                i < 2 and len(labels) >= 2 and token(labels[1-i]) in TITLES):
            company(label)


def report_window(groups, meta):
    """Use confirmed boundaries only. The last posting need not be the closing date."""
    result = dict(meta)
    for source, key in (("_start", "from"), ("_end", "through")):
        if source in groups:
            require(key not in meta or meta[key] == groups[source], "Conflicting report period.")
            result[key] = groups[source]
    return result


def bounds(groups, meta, dates):
    window = report_window(groups, meta)
    start = window.get("from", "")
    end = window.get("through", max(dates))
    require(start <= min(dates) and max(dates) <= end, "Journal date outside the report period.")
    return end


def closed(meta, end, roles, postings, totals):
    """Project income and expense balances before the fiscal boundary into equity once."""
    if meta.get("importChecks") != 2:
        return totals
    retained = [n for n, role in roles.items() if role == "EQUITY" and
                (token(n) in ("retainedearnings", "retainedprofits") or n == meta.get("_retained"))]
    if len(retained) != 1:
        return totals
    m = meta.get("fiscalStartMonth", 1)
    stop = date.fromisoformat(end)
    boundary = date(stop.year - int(stop.month < m), m, 1).isoformat()
    result = Counter(totals)
    for when, name, value in postings:
        if when < boundary and roles[name] in PROFIT:
            result[name] -= value
            result[retained[0]] += value
    return result


def trial(meta, end, roles, postings, raw, reported, *, evidence=None):
    if Counter(raw) == Counter(reported):
        return raw
    projected = closed(meta, end, roles, postings, raw)
    if Counter(projected) != Counter(reported):
        return raw
    if evidence is not None and meta.get("manualAudit"):
        retained = [name for name, role in roles.items() if role == "EQUITY" and
                    (token(name) in ("retainedearnings", "retainedprofits") or name == meta.get("_retained"))]
        require(len(retained) == 1, "Review the retained earnings account.")
        evidence["_projection"] = dict(account=retained[0], month=meta["fiscalStartMonth"], trial=dict(reported))
    return projected


def chronology(row, issued, through, at, settled=None):
    if row.get("due"):
        require(day(row["due"]) >= issued, at + " has a due date before the document date.")
    if row.get("fullypaidondate"):
        value = day(row["fullypaidondate"])
        require(issued <= value <= through and (not settled or value == settled),
                at + " has a paid date inconsistent with the document, payments or report period.")


def settlement(row, total, due, at, *, paid=None, credited=None):
    """Check explicit settlement evidence independently of the calculated open amount."""
    for label in row.get("_statuses", []):
        settlement({"status":label}, total, due, at)
    status = token(row.get("status", row.get("paymentstatus", "")))
    if status in ("paid", "paidinfull", "fullypaid", "closed", "settled"):
        require(due == 0, at + " is marked paid but still has a balance.")
    elif status in ("unpaid", "open", "awaitingpayment", "awaitingpaymentoverdue", "overdue"):
        require(due > 0, at + " is open but has no balance.")
    elif status in ("partiallypaid", "partialpayment", "partpaid"):
        require(0 < due < total, at + " has an inconsistent partially paid balance.")
    elif status in ("void", "voided", "deleted", "draft", "cancelled"):
        raise ValueError(at + " is not an approved document.")
    evidence = []
    for keys, expected in ((("amountpaid", "invoiceamountpaid", "billamountpaid", "paidamount"), paid),
                           (("amountcredited", "invoiceamountcredited", "billamountcredited"), credited)):
        values = {amount(row[key]) for key in keys if row.get(key)}
        if values:
            value = next(iter(values))
            require(len(values) == 1 and 0 <= value <= total - due and (expected is None or value == expected),
                    at + " has a conflicting amount paid or credited. Check payments and credits.")
            evidence.append(value)
    if len(evidence) == 2:
        require(sum(evidence) == total - due, at + " has a conflicting paid and credited balance.")
    if row.get("fullypaidondate"):
        require(due == 0, at + " has a paid date but still has a balance.")


def describe(lines):
    return " · ".join(dict.fromkeys(s for s in lines if s))


def revisions(history, reference):
    """Require pairs of exact original/reversal postings followed by one live version."""
    msg = f"Review revision of {reference}. Expected a complete original and reversal before each edit."
    require(len(history) % 2 == 1, msg)
    for original, reversal in zip(history[:-1:2], history[1::2]):
        date1, lines1 = original
        date2, lines2 = reversal
        require(date1 == date2 and Counter(lines1) == Counter((k, -v) for k, v in lines2), msg)


def xero_history(journals, docs):
    from collections import defaultdict
    grouped = defaultdict(list)
    for j in journals.values():
        if j["SourceType"] in ("ACCREC", "ACCPAY"):
            grouped[j["SourceID"]].append(j)
    documents = {d["InvoiceID"]: d for d in docs.values()}
    for uid, entries in grouped.items():
        if len(entries) == 1:
            continue
        entries.sort(key=lambda j: j["JournalNumber"])
        revisions([(j["JournalDate"], [(l["AccountID"], amount(l["NetAmount"]))
                    for l in j["JournalLines"]]) for j in entries], uid)
        for j in entries[:-1]:
            j["Counterparty"] = ["Vendor" if j["SourceType"] == "ACCPAY" else "Customer",
                                 documents[uid]["Contact"]["ContactID"]]
            j["RevisionOf"] = uid
            j["SourceID"] = j["JournalID"]
            j["SourceType"] = "MANJOURNAL"


def working_details(controls, originals):
    """Carry the proof separately from the working rows so reopening can check it."""
    from qbo_migration import TXNS
    evidence = {}
    for kind in TXNS:
        for uid, obj in originals.get(kind, {}).items():
            proof = {}
            for role in ("Vendor", "Customer"):
                if ref := (obj.get(role + "Ref") or {}).get("value"):
                    proof["contact"] = [role, ref]
            for field, key in (("PrivateNote", "description"), ("Prepayment", "prepayment"),
                               ("RevisionOf", "revisionOf"), ("BankEvidence", "bankEvidence")):
                if obj.get(field):
                    proof[key] = obj[field]
            if proof:
                evidence[uid] = proof
    controls["manualDetails"] = evidence


def prepayment(postings, supplier, ref):
    from qbo_migration import dollars
    side = {"CURRENT_ASSET", "NON_CURRENT_ASSET"} if supplier else {"CURRENT_LIABILITY", "NON_CURRENT_LIABILITY"}
    sign = 1 if supplier else -1
    accounts = {name for role, name, value in postings if role in side}
    require(len(accounts) == 1 and any(role == "BANK" for role, _, _ in postings)
            and all((role == "BANK" and value * sign < 0) or (role in side and value * sign > 0)
                    for role, _, value in postings), "Check bank and advance accounts for prepayment " + ref)
    return dict(account=next(iter(accounts)), reference=ref, side="Supplier" if supplier else "Customer",
                remaining=dollars(sum(sign * value for role, _, value in postings if role in side)))
