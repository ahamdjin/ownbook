"""Cross-check additional financial evidence before posting either provider's rows."""

from migration import require
from preservation.reader import amount, day
from qbo_reports import token
from .manual import normalize_dates
from .reference_fields import version

DOCUMENTS = {"OpenInvoices", "UnpaidBills", "Invoices", "Bills"}
TRANSFERS = {"Applications", "Allocations"}
YES = {"yes", "y", "true", "1"}
NO = {"no", "n", "false", "0"}
POSTING = {"isposted", "posted", "approved", "approvalstatus", "postingstatus", "isdraft", "draft", "isposting",
           "posting", "nonposting", "isnonposting", "isapproved"}
NOT_POSTED = {"draft", "unposted", "notposted", "nonposting", "pendingapproval",
              "awaitingapproval", "submitted", "rejected", "unapproved", "notapproved", "notauthorised", "notauthorized"}
MONEY = {
    "amountpaid": ("amountpaid", "invoiceamountpaid", "billamountpaid", "paidamount"),
    "amountcredited": ("amountcredited", "invoiceamountcredited", "billamountcredited", "creditedamount"),
    "total": ("total", "totalamount", "invoicetotal", "billtotal", "grosstotal", "invoiceamount", "billamount", "originalamount"),
    "open": ("openbalance", "amountdue", "balancedue", "outstanding", "amountremaining", "balance", "invoicebalance", "billbalance", "remainingbalance"),
}
DATES = {"date": ("date", "transactiondate", "invoicedate", "billdate"), "due": ("due", "duedate"),
         "fullypaidondate": ("fullypaidondate", "fullypaiddate", "paidinfulldate", "paiddate")}
REFUNDS = {"amountrefunded", "refundedamount", "refundamount"}
DOC_FIELDS = REFUNDS | {"ispaid", "paid", "fullypaid", "isfullypaid"}.union(*MONEY.values(), *DATES.values())


def document_headings(headings, keys, *, xero):
    """Use a supplemental heading when its primary column is missing.

    Leave every other column available for independent raw-value comparison.
    """
    aliases = {
        "date": DATES["date"], "due": DATES["due"],
        "total" if xero else "amount": MONEY["total"],
        "open" if xero else "balance": MONEY["open"],
    }
    raw = [token(v) for v in headings]
    for key, labels in aliases.items():
        if key not in keys:
            for i, name in enumerate(raw):
                if name in labels:
                    keys[i] = key
                    break


def bank_amount(deposit, withdrawal, signed, at):
    """Inputs are integer cents. A signed total must agree with the supplied sides."""
    require(min(deposit, withdrawal) >= 0 and not (deposit and withdrawal)
            and (signed is None or signed == deposit - withdrawal),
            at + " has conflicting bank deposit and withdrawal amounts.")
    return deposit - withdrawal


def check_total(row, dr, cr, at):
    require((amount(row.get("debit", "")), amount(row.get("credit", ""))) == (dr, cr),
            at + " grand total differs from the rows. Export the full report.")


DOC_CONTROLS = POSTING | DOC_FIELDS
TRIAL_CONTROLS = {"closingbalance", "endingbalance", "balance", "netamount"}
JOURNAL_CONTROLS = POSTING | {"netamount"}


def controls(kind):
    if kind in DOCUMENTS:
        return DOC_CONTROLS
    if kind == "TrialBalance":
        return TRIAL_CONTROLS
    if kind in {"Journal", "GeneralLedger"}:
        return JOURNAL_CONTROLS
    if kind in TRANSFERS or kind == "BankReconciliation":
        return POSTING
    return set()


def posting(values, at):
    for key in ("status", "paymentstatus", "invoicestatus", "billstatus", "transactionstatus"):
        require(token(values.get(key, "")) not in NOT_POSTED, at + " needs an approved posting.")
    for key in POSTING.intersection(values):
        value = token(values[key])
        if key == "approvalstatus":
            valid = value in {"approved", "authorised", "authorized", "posted"}
        elif key == "postingstatus":
            valid = value in {"posted", "posting", "approved"}
        elif key in {"isposted", "posted", "isposting", "posting", "isapproved", "approved"}:
            valid = value in YES | {"posted", "posting", "approved"}
        else:
            valid = value in NO
        require(valid, at + " needs an approved posting. Check the draft or approval flag.")


def date_value(value, meta, at):
    item = {"date": value}
    normalize_dates([item], meta.get("dateOrder", "MDY"), at)
    return day(item["date"])


def date_columns(keys, labels, origin):
    """Allow distinct date aliases only if every populated value agrees."""
    if version(origin) < 2 or keys.count("date") < 2:
        return ()
    columns = tuple(i for i, key in enumerate(keys) if key == "date")
    return columns if len({token(labels[i]) for i in columns}) == len(columns) else ()


def merge_dates(columns, cells, origin, at):
    if not columns:
        return cells
    values = [cells[i] for i in columns if i < len(cells) and cells[i]]
    if not values:
        return cells
    require(len({date_value(v, origin, at) for v in values}) == 1, at + " has conflicting dates.")
    # Preserve the complete source row for custom fields and review.
    result = list(cells)
    for i in columns:
        if i < len(result):
            result[i] = values[0] if i == columns[0] else ""
    return result


def document(row, values, meta, at):
    for name in REFUNDS.intersection(values):
        require(amount(values[name]) == 0, at + " includes a refund. Review the refund and credit transactions before posting.")
    for k in ("ispaid", "paid", "isfullypaid", "fullypaid"):
        if k not in values:
            continue
        flag = values[k].casefold()
        if k == "paid" and flag not in (YES | NO) - {"0", "1"}:
            require(amount(row.setdefault("amountpaid", values[k])) == amount(values[k]),
                    at + " has conflicting paid amounts.")
        else:
            require(flag in YES | NO, at + " has an unclear paid flag.")
            row.setdefault("_statuses", []).append("paid" if flag in YES else "unpaid")
    for field, aliases in MONEY.items():
        key = field if "tenantId" in meta else {"total": "amount", "open": "balance"}.get(field, field)
        for label in aliases:
            if label in values:
                require(amount(row.setdefault(key, values[label])) == amount(values[label]),
                        at + " has conflicting " + field + " amounts.")

    for key, labels in DATES.items():
        for label in labels:
            if label in values:
                current = row.setdefault(key, values[label])
                if current != values[label]:
                    require(date_value(current, meta, at) == date_value(values[label], meta, at), at + " has conflicting " + key + " dates.")


def validate(kind, row, values, meta, at):
    fields = controls(kind)
    if not fields:
        return
    if kind == "TrialBalance":
        for label in fields.intersection(values):
            require(amount(values[label]) == amount(row.get("debit", "")) - amount(row.get("credit", "")),
                    at + " trial balance disagrees with its closing balance.")
        return
    posting(values, at)
    if kind in DOCUMENTS:
        document(row, values, meta, at)
    elif "netamount" in fields and "netamount" in values and ("debit" in row or "credit" in row):
        require(amount(values["netamount"]) == amount(row.get("debit", "")) - amount(row.get("credit", "")),
                at + " net amount differs from the debit or credit.")
