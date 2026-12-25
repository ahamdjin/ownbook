"""Read Intuit detail reports without assuming a fixed order of columns."""

import re
from collections import Counter
from datetime import date

from migration import cents, require


def report_cents(raw):
    # QBO report cells can omit the leading zero, including ".00" and ".25".
    return cents(re.sub(r"^(-?)\.(?=\d)", r"\g<1>0.", raw))


def token(text):
    return re.sub("[^a-z0-9]", "", text.lower())


FIELDS = {
    "subtnatamount": "natural",
    "txdate": "date",
    "date": "date",
    "txndate": "date",
    "transactiondate": "date",
    "txntype": "type",
    "transactiontype": "type",
    "type": "type",
    "docnum": "ref",
    "num": "ref",
    "number": "ref",
    "refnumber": "ref",
    "accountname": "account",
    "account": "account",
    "name": "party",
    "customer": "party",
    "debtamt": "debit",
    "debitamt": "debit",
    "debit": "debit",
    "creditamt": "credit",
    "credit": "credit",
    "memo": "memo",
    "memodescription": "memo",
}


def column(col):
    keys = [m["Value"] for m in col.get("MetaData", []) if m["Name"] == "ColKey"]
    for label in [*keys, col.get("ColTitle", ""), col.get("ColType", "")]:
        if token(label) in FIELDS:
            return FIELDS[token(label)]


def sections(rows, parent=None):
    for row in rows:
        if "Rows" in row or row.get("type") == "Section":
            cells = row.get("Header", {}).get("ColData", [])
            account = next((str(c["id"]) for c in cells if c.get("id")), parent)
            yield from sections(row.get("Rows", {}).get("Row", []), account)
        elif row.get("type") != "Summary":
            require("ColData" in row, "Unknown QBO report row")
            yield parent, row["ColData"]


def explicit_empty(payload):
    options = [
        str(o.get("Value")).lower()
        for o in payload["Header"].get("Option", [])
        if o.get("Name") == "NoReportData"
    ]
    if options != ["true"]:
        return False
    require(
        not list(sections(payload["Rows"].get("Row", []))),
        "NoReportData conflicts with detail rows",
    )
    return True


def parse_report(
    payload,
    source,
    journal,
    *,
    paired_accrual=False,
    accounts=None,
    nonposting=None,
    void_ids=(),
    zero_rows=None,
):
    header = payload["Header"]
    expected = (
        {"journal", "journalreport"}
        if journal
        else {"generalledger", "generalledgerdetail"}
    )
    require(
        token(header["ReportName"]) in expected
        and header["Currency"] == "USD"
        and (
            header.get("ReportBasis", "").lower() == "accrual"
            or (journal and paired_accrual and "ReportBasis" not in header)
        )
        and header["StartPeriod"] == source["from"]
        and header["EndPeriod"] == source["through"],
        "QBO report date, currency, basis or name mismatch",
    )
    if explicit_empty(payload):
        return
    columns = [column(c) for c in payload["Columns"]["Column"]]
    known = [k for k in columns if k]
    natural = (
        not journal
        and accounts is not None
        and "natural" in known
        and not {"debit", "credit"}.intersection(known)
    )
    require(
        len(known) == len(set(known))
        and {"date", "type"} <= set(known)
        and (natural or {"debit", "credit"} <= set(known))
        and (not journal or "account" in known),
        "Missing or ambiguous QBO report columns",
    )
    previous = None
    for parent, cells in sections(payload["Rows"]["Row"]):
        require(len(cells) == len(columns), "Unexpected QBO report width")
        if all(
            not (cell.get("id") or str(cell.get("value", "")).strip()) for cell in cells
        ):
            previous = None
            continue
        fields = {k: c for k, c in zip(columns, cells) if k}

        def text(key, fields=fields):
            return str(fields.get(key, {}).get("value", "")).strip()

        def identifier(key, fields=fields):
            return str(fields.get(key, {}).get("id") or "").strip()

        day, kind, uid = text("date"), text("type"), identifier("type")
        if (
            not journal
            and token(day) in ("beginningbalance", "openingbalance")
            and not uid
        ):
            continue
        if journal and not kind and day in ("", "0-00-00") and previous:
            require(
                (uid == previous[2]) if day else (not uid or uid == previous[2]),
                "Ambiguous journal continuation",
            )
            day, kind, uid = previous
        require(
            uid
            and kind
            and source["from"] <= day <= source["through"]
            and date.fromisoformat(day).isoformat() == day,
            "Missing transaction ID, type or date in QBO report",
        )
        previous = (day, kind, uid)
        if nonposting is not None and uid in void_ids:
            require(
                all(
                    report_cents(text(k) or "0") == 0
                    for k in ("debit", "credit", "natural")
                ),
                "Voided record still has a monetary posting. Review ID " + uid,
            )
            if zero_rows is not None:
                zero_rows[journal, day, token(kind), uid] += 1
            nonposting.add((uid, day, kind))
            continue
        account = identifier("account") or (parent if not journal else None)
        if (
            nonposting is not None
            and token(kind)
            in {
                "inventoryqtyadjust",
                "inventoryadjust",
                "inventoryquantityadjustment",
                "inventoryqtyadjustment",
                "inventoryadjustment",
                "payment",
                "billpayment",
                "billpaymentcheck",
                "billpaymentcreditcard",
            }
            and all(report_cents(text(k) or "0") == 0 for k in ("debit", "credit", "natural"))
        ):
            if zero_rows is not None:
                zero_rows[journal, day, token(kind), uid] += 1
            nonposting.add((uid, day, kind))
            continue
        require(account, "Missing QBO account ID")
        if natural:
            # Intuit's subt_nat_amount is presented on the account's normal side.
            # Never guess from an untyped "Amount" label or a transaction memo.
            from book import ROOTS
            from qbo_migration import ROLES

            role = ROLES.get(accounts.get(account, {}).get("AccountType"))
            require(role in ROOTS, "Unknown ledger account type for " + account)
            net = report_cents(text("natural"))
            if ROOTS[role] in ("Income", "Equity", "Liabilities"):
                net = -net
            dr, cr = max(0, net), max(0, -net)
        else:
            dr, cr = [report_cents(text(side) or "0") for side in ("debit", "credit")]
        if (
            nonposting is not None
            and dr == cr == 0
            and any(text(k) for k in ("debit", "credit", "natural"))
        ):
            if zero_rows is not None:
                zero_rows[journal, day, token(kind), uid] += 1
            nonposting.add((uid, day, kind))
            continue
        require(min(dr, cr) == 0 and max(dr, cr) > 0, "Invalid QBO debit or credit")
        yield (
            uid,
            day,
            kind,
            account,
            dr,
            cr,
            text("ref"),
            identifier("party"),
            text("memo"),
        )


def compare_reports(journal, ledger):
    def sides(lines):
        result = Counter()
        for uid, day, _, account, dr, cr, *_ in lines:
            result[uid, day, account, bool(cr)] += dr + cr
        return result

    require(
        journal and sides(journal) == sides(ledger),
        "Journal and general ledger disagree by transaction, date, account or side",
    )


def trial_balances(report, end):
    """Net cents by source account ID. An unidentifiable row cannot establish a balance."""
    h = report["Header"]
    require(
        token(h["ReportName"]) == "trialbalance"
        and h["EndPeriod"] == end
        and h.get("ReportBasis", "").lower() == "accrual"
        and h.get("Currency") == "USD",
        "Trial balance date, currency or basis mismatch",
    )
    if explicit_empty(report):
        return {}
    labels = [column(c) for c in report["Columns"]["Column"]]
    require(
        all(labels.count(x) == 1 for x in ("account", "debit", "credit")),
        "Unknown trial balance columns",
    )
    balances = {}
    for _, cells in sections(report["Rows"]["Row"]):
        require(len(cells) == len(labels), "Trial balance width mismatch")
        fields = dict(zip(labels, cells))
        uid = fields["account"].get("id")
        dr, cr = [
            report_cents(str(fields[k].get("value") or "0"))
            for k in ("debit", "credit")
        ]
        require(
            uid and uid not in balances and min(dr, cr) == 0,
            "Unidentified or duplicate trial balance account",
        )
        balances[uid] = dr - cr
    require(sum(balances.values()) == 0, "Trial balance out of balance")
    require(balances, "Unverified empty trial balance")
    return balances


def reconcile_checkpoint(journal, expected, end, accounts, company, label):
    """Compare account balances at the cutoff, without posting year-end transfers."""
    from calendar import month_name

    totals = Counter()
    for _, day, _, account, dr, cr, *_ in journal:
        if day <= end:
            totals[account] += dr - cr
    if totals == Counter(expected):
        return None

    # QBO can display earlier-year P&L in a single retained earnings account.
    # Only allow that precise presentation with explicit source metadata.
    error = label + " trial balance differs from the journal"
    month = company.get("FiscalYearStartMonth")
    retained = [
        uid
        for uid, row in accounts.items()
        if row.get("AccountType") == "Equity"
        and row.get("AccountSubType") == "RetainedEarnings"
    ]
    require(month in list(month_name)[1:] and len(retained) == 1, error)
    first_month = list(month_name).index(month)
    cutoff = date.fromisoformat(end)
    first_day = date(
        cutoff.year - (cutoff.month < first_month), first_month, 1
    ).isoformat()
    for _, day, _, account, dr, cr, *_ in journal:
        if day < first_day and accounts[account]["AccountType"] in {
            "Income",
            "Other Income",
            "Expense",
            "Cost of Goods Sold",
            "Other Expense",
        }:
            totals[account] -= dr - cr
            totals[retained[0]] += dr - cr
    require(totals == Counter(expected), error)
    return dict(asOf=end, fiscalStart=first_day, retainedEarningsAccount=retained[0])
