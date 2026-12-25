"""Validate raw export evidence before provider-specific aliases lose its meaning."""
import re
from pathlib import PurePath
from collections import Counter

from migration import require
from preservation.reader import amount, csv_lines
from qbo_reports import token
from .reference_fields import version
from .financial_columns import DOCUMENTS, TRANSFERS, YES, NO, validate

DIRECTORY = {"Contacts", "Customer", "Vendor", "Account", "Accounts", "Item", "Items"}
REQUIRED_HEADINGS = {
    "openinvoices", "unpaidbills", "customers", "customercontactlist", "vendors",
    "vendorcontactlist", "contacts", "items", "productsandservices", "invoices",
    "bills", "bankreconciliation", "bankreconciliationreport", "payments",
    "allocations", "trialbalance", "accountlist", "chartofaccounts", "generalledger", "journal",
}
INACTIVE = {"archived", "inactive", "deleted", "disabled"}
VOID = {"void", "voided", "deleted", "draft", "cancelled", "canceled", "archived"}


BASIS = ("accountingbasis", "accountingmethod", "reportbasis", "reportingbasis", "basis")
# A report footer can include a timestamp in the same cell or a separate cell.
# Don't interpret a transaction memo containing "cash basis" as a report label.
CASH_LABEL = re.compile(
    r"(?:cash[\s-]+basis|(?:(?:accounting|report(?:ing)?)\s*(?:method|basis)|basis)"
    r"\s*[:=, -]*cash(?:\s+basis)?)", re.I,
)
STAMP = re.compile(
    r"(?:\d|mon(?:day)?|tue(?:sday)?|wed(?:nesday)?|thu(?:rsday)?|fri(?:day)?|sat(?:urday)?|"
    r"sun(?:day)?|jan(?:uary)?|feb(?:ruary)?|mar(?:ch)?|apr(?:il)?|may|jun(?:e)?|jul(?:y)?|"
    r"aug(?:ust)?|sep(?:tember)?|oct(?:ober)?|nov(?:ember)?|dec(?:ember)?|printed|generated|as of)"
    r"(?=\b|\d).*\d", re.I,
)


# A printed page counter can precede or follow the basis and timestamp.
# Restrict removal to a complete counter at the outer edge of the footer.
PAGE = r"page\s+\d+(?:\s*(?:of|/)\s*\d+)?"
PAGE_EDGE = re.compile(rf"^{PAGE}\b|\b{PAGE}$", re.I)
DATE_STAMP = re.compile(r"(?:(?:as of|printed|generated)\s+)?\d{1,4}[-./]\d{1,2}[-./]\d{1,4}", re.I)


PAGE_COUNTER = re.compile(rf"\b{PAGE}\b", re.I)
MONTH_NAME = (
    r"(?:jan(?:uary)?|feb(?:ruary)?|mar(?:ch)?|apr(?:il)?|may|jun(?:e)?|jul(?:y)?|"
    r"aug(?:ust)?|sep(?:t(?:ember)?)?|oct(?:ober)?|nov(?:ember)?|dec(?:ember)?)"
)
DATE_VALUE = (
    r"(?:"
    r"\d{1,4}[-./]\d{1,2}[-./]\d{1,4}|"
    rf"(?:\d{{1,2}}\s+{MONTH_NAME}|{MONTH_NAME}\s+\d{{1,2}}),?\s+\d{{4}})"
)
PRINT_DATE = re.compile(r"(?:(?:as of|printed|generated)(?: on)?\s+)?" + DATE_VALUE, re.I)
PRINT_DAY = (
    r"(?:(?:report\s+)?(?:as of|printed|generated|run date|print date|run)(?: on)?[\s:=]+)?"
    r"(?:(?:mon(?:day)?|tue(?:sday)?|wed(?:nesday)?|thu(?:rsday)?|fri(?:day)?|"
    r"sat(?:urday)?|sun(?:day)?)[,\s]+)?" + DATE_VALUE
)
PRINT_CLOCK = r"(?:(?:run time|print time|at)[\s:=]+)?\d{1,2}:\d{2}(?::\d{2})?"
PRINT_TIME = PRINT_CLOCK + r"(?:\s*[ap]m)?(?:\s+(?:[a-z]{2,5}|[+-]\d\d:?\d\d))?"
PRINT_DETAIL = re.compile(rf"(?:{PRINT_DAY}(?:[\s,|;]+{PRINT_TIME})?|{PRINT_TIME})", re.I)

# A timestamp can be one ISO cell or separate print fields. Match complete
# fragments only so customer names and free-text notes stay out of this rule.
PRINT_ZONE = r"(?:\s*Z|\s*(?:(?:GMT|UTC)\s*)?[+-]\d{2}:?\d{2}|\s+[a-z]{2,5})"
ZONED_CLOCK = rf"{PRINT_CLOCK}(?:\.\d+)?(?:\s*[ap]m)?{PRINT_ZONE}?"
ZONED_DETAIL = re.compile(rf"(?:{PRINT_DAY}(?:(?:T|[\s,|;]+){ZONED_CLOCK})?|{ZONED_CLOCK})", re.I)


def cash_footer(cells, *, policy):
    # A date in the first column and a memo in the last are not a footer.
    if not cells or not any("cash" in cell.casefold() for cell in cells):
        return False
    paginated = policy >= 12
    separators = " \t|,;:-" + ("–—" if paginated else "")
    label = " ".join(cells).strip(separators)
    # A counter can also separate the basis and date, even across CSV cells.
    # Keep the original cell count for the free-form timestamp heuristic.
    if policy >= 13:
        label = PAGE_COUNTER.sub(" ", label).strip(separators)
    elif paginated:
        label = PAGE_EDGE.sub("", label).strip(separators)
    detail = ZONED_DETAIL if policy >= 15 else PRINT_DETAIL
    for match in CASH_LABEL.finditer(label):
        left, right = (part.strip(separators) for part in (label[:match.start()], label[match.end():]))
        # Date and time can straddle the basis. Accept only complete print
        # details on both sides, never arbitrary text from a journal row.
        if policy >= 14 and all(not part or detail.fullmatch(part) for part in (left, right)):
            return True
        if left and right:
            continue
        stamp = left or right
        if not stamp or (paginated and DATE_STAMP.fullmatch(stamp)):
            return True
        if policy >= 13 and PRINT_DATE.fullmatch(stamp):
            return True
        if STAMP.match(stamp) and (len(cells) <= 2 or re.search(r"\d:\d\d", stamp)):
            return True
    return False


def accrual(rows, at, meta=None):
    for row in rows:
        cells = [v for v in row if v]
        if version(meta) >= 7:
            require(not cash_footer(cells, policy=version(meta)), at + " needs accrual basis.")
        words = token(" ".join(cells))
        require(words not in {"cashbasis", "accountingmethodcash", "basiscash", "reportbasiscash"},
                at + " needs accrual basis.")


COMPANY_IDS = ("companyid", "realmid", "tenantid", "organisationid", "organizationid")
COMPANY_NAMES = ("companyname", "organisationname", "organizationname", "tenantname")
CURRENCIES = ("currency", "currencycode", "accountcurrency", "statementcurrency")
RATES = ("exchangerate", "currencyrate")
REPORT_METADATA = COMPANY_IDS + COMPANY_NAMES + CURRENCIES + RATES + BASIS

def check_label(meta, label, title):
    """Check labeled metadata above the table against the same rules as each row."""
    parts = re.split(r"\s*[:=,]\s*", label, maxsplit=1)
    if len(parts) != 2:
        return False
    key, value = token(parts[0]), parts[1]
    if key in BASIS:
        require(token(value) in ("accrual", "accrualbasis"), title + " needs accrual basis.")
    elif key in COMPANY_IDS + COMPANY_NAMES + CURRENCIES + RATES:
        scope(meta, {key: value}, title)
    else:
        return False
    return True


def row_values(header, cells, at):
    """Check duplicate values before any column can overwrite its neighbor."""
    require(not any(cells[len(header):]), at + " extends past the header.")
    values = {}
    for key, val in zip(header, cells):
        if key and val:
            require(values.setdefault(key, val) == val, at + " has conflicting " + key + " columns.")
    return values


def scope(meta, values, at):
    if version(meta) >= 7:
        for key in BASIS:
            if key in values:
                require(token(values[key]) in ("accrual", "accrualbasis"), at + " needs accrual basis.")
    name = meta.get("company") or meta.get("tenantName")
    identifier = str(meta.get("realm") or meta.get("tenantId") or "")
    for k in COMPANY_IDS:
        if k in values:
            if meta.get("evidenceVersion") == 2:
                from company_sources import tenant_id
                same = tenant_id(values[k]) == tenant_id(identifier) if "tenantId" in meta else values[k] == identifier
            else:
                same = values[k].casefold() == identifier.casefold()
            require(same, at + " belongs to a different company ID.")
    for k in COMPANY_NAMES:
        if k in values:
            require(" ".join(values[k].split()).casefold() == " ".join(name.split()).casefold(),
                    at + " belongs to a different company.")
    currency_evidence(values, at)


def currency_evidence(values, at):
    for k in CURRENCIES:
        if k in values:
            require(values[k].upper() == "USD", at + " uses another currency. Supply USD amounts.")
    for k in RATES:
        if k in values:
            from .line_evidence import number
            require(number(values[k], at) == 1, at + " has a non-USD exchange rate.")


def lifecycle(values, at, directory):
    flags = set()
    for k in ("active", "isactive", "inactive", "isinactive", "archived", "isarchived",
              "voided", "isvoided", "void", "deleted", "isdeleted"):
        if k in values:
            flag = token(values[k])
            require(flag in YES | NO, at + " has an unclear " + k + " flag.")
            flags.add((flag in YES) == (k in {"active", "isactive"}))
    for k in ("status", "contactstatus", "itemstatus", "accountstatus", "paymentstatus",
              "transactionstatus", "invoicestatus", "billstatus"):
        status = token(values.get(k, ""))
        if status in VOID | INACTIVE:
            flags.add(False)
        elif status in {"active", "enabled"}:
            flags.add(True)
    require(len(flags) < 2, at + " has conflicting active or void flags.")
    require(directory or False not in flags, at + " is void, deleted or inactive. Supply only approved transactions.")
    return False not in flags


def check_inventory(groups):
    if empty := groups.get("_emptyReports"):
        raise ValueError(", ".join(empty) + " has headings but no records. Replace or omit this empty report.")
    if missing := groups.get("_missingHeaders"):
        raise ValueError(", ".join(missing) + " needs a recognized header. Match the export columns or replace the file.")


def bind(groups, meta, title, rows, origin, kind, records):
    if not (meta or {}).get("evidenceVersion"):
        return
    h = origin.get("header", 0)
    if kind == "Archive only":
        # Keep arbitrary supporting exports available for mapping. A broken core
        # file must not quietly become an optional attachment.
        stem = token(PurePath(title.split(" / ")[-1]).stem)
        # A BOM-only CSV or blank worksheet has no rows. Keep attachments
        # such as Invoices.pdf available without treating them as tables.
        tabular = title.lower().endswith(".csv") or " / " in title
        if (stem in REQUIRED_HEADINGS and (rows or (version(meta) >= 6 and tabular))
                and (version(meta) >= 3 or not origin.get("mappedHeadings"))):
            groups.setdefault("_missingHeaders", []).append(title)
        return
    if not records and kind in DIRECTORY | TRANSFERS | {"BankReconciliation"}:
        # A genuinely empty optional directory remains visible under empty
        # exports in review. Never give unreadable data rows the same treatment.
        optional = kind in {"Customer", "Vendor", "Contacts", "Item", "Items"}
        if not optional or any(any(cells) for cells in rows[h+1:]):
            groups.setdefault("_emptyReports", []).append(title)
    accrual(rows, title, meta)
    mapped = origin.get("mappedHeadings")
    headings = mapped or rows[h]
    header = [token(k) for k in rows[h]]
    # Validate the same columns the reader used. Remapping must not silence
    # original evidence such as a draft flag, company ID or currency.
    additional = []
    if mapped and version(meta) >= 3:
        require(h == origin["mappedHeaderIndex"] and len(mapped) >= len(header), title + " needs matching headings.")
        for i, name in enumerate(mapped):
            key = token(name)
            if i >= len(header):
                header.append(key)
            elif key and key != header[i]:
                additional.append((i, key))
    # QuickBooks grouping labels can precede the first named field.
    grouped = {"Journal", "GeneralLedger", "TrialBalance", "OpenInvoices", "UnpaidBills"}
    blanks = [i for i, label in enumerate(headings) if not label.strip()
              and not (i == 0 and meta.get("realm") and kind in grouped)]
    current = meta.get("evidenceVersion") == 2
    for row in records:
        index = int(row["_row"] if "_row" in row else row["_at"].rsplit(" ", 1)[1]) - 1
        at = f"{title} row {index+1}"
        cells = rows[index]
        values = row_values(header, cells, at)
        for i, key in additional:
            if i < len(cells) and cells[i]:
                require(values.setdefault(key, cells[i]) == cells[i],
                        at + " has conflicting mapped " + key + " columns.")
        if meta.get("connectionVersion"):
            from .connections import bind
            bind(kind, row, values, meta, at)
        if current:
            validate(kind, row, values, meta, at)
            if kind in {"Contacts", "Customer", "Vendor"}:
                values.pop("companyname", None)
        elif kind in {"Contacts","Customer","Vendor"} and values.get("companyname") in (
                row.get("name"),row.get("party")):
            # The customer's own trading name can be repeated in a directory.
            values.pop("companyname", None)
        scope(meta, values, at)
        if kind == "BankReconciliation" and "balance" in values:
            require(not row.get("closing") or amount(row["closing"]) == amount(values["balance"]),
                    at + " has conflicting statement balances. Label running balances separately.")
            row.setdefault("closing", values["balance"])
        if kind == "Journal" and "amount" in values and (row.get("debit") or row.get("credit")):
            require(abs(amount(values["amount"])) == abs(amount(row.get("debit","")) - amount(row.get("credit",""))),
                    at + " amount differs from the debit or credit.")
        if any(i < len(cells) and cells[i] for i in blanks):
            raise ValueError(at + " has a value without a column header.")
        active = lifecycle(values, at, kind in DIRECTORY)
        if kind in DIRECTORY and not active:
            row["_inactive"] = True
        if kind in {"Account","Accounts"}:
            for label in ("balance","closingbalance","endingbalance"):
                if label in values:
                    name = row.get("account") or row.get("name")
                    groups.setdefault("_chartEvidence", []).append((name, amount(values[label]), at))
        if version(meta) < 3 and (kind in TRANSFERS or kind == "Journal"):
            bill = {"billpaymentid","billpaymentno","billid","appliedtobill","billnumber","billno"}
            sale = {"invoiceid","appliedtoinvoice","invoicenumber","invoiceno"}
            sides = {side for side, labels in (("Bill",bill),("Invoice",sale)) if labels & values.keys()}
            require(len(sides) <= 1, at + " mixes invoice and bill target types.")
            if sides:
                side = sides.pop()
                require(row.setdefault("_targetKind", side) == side, at + " has a conflicting bill or invoice target type.")
        if kind in TRANSFERS:
            row["_strict"] = True
            for k in ("contactname", "customer", "vendor", "supplier"):
                if version(meta) < 3 and k in values:
                    key = "party" if kind == "Allocations" else "name"
                    require(row.setdefault(key, values[k]) == values[k], at + " has conflicting payment contacts.")
            if values.get("paymentdate") and not meta.get("connectionVersion"):
                require(row.setdefault("date", values["paymentdate"]) == values["paymentdate"],
                        at + " has conflicting payment dates.")
            for k in ("amount", "paymentamount"):
                if k in values:
                    require(row.setdefault("_paymentTotal", amount(values[k])) == amount(values[k]),
                            at + " has a conflicting payment amount.")
        if kind in DOCUMENTS:
            if kind == "Invoices":
                require("billid" not in values, at + " has a bill ID on an invoice.")
            if kind == "OpenInvoices":
                require("billid" not in values, at + " has conflicting document IDs.")
            if kind in ("Invoices","Bills") and "amount" in values and row.get("total"):
                require(amount(values["amount"]) in (amount(row["total"]),amount(row.get("LineAmount",row["total"]))),
                        at + " has conflicting document amounts.")
            for k in ("paymentstatus","invoicestatus","billstatus"):
                if k in values:
                    row.setdefault("_statuses", []).append(values[k])
            for k in ("openbalance","amountdue","balancedue","outstanding"):
                if k in values:
                    require(amount(values[k]) == amount(row.get("open", row.get("balance",""))),
                            at + " has conflicting open amounts.")
            if kind in ("OpenInvoices","UnpaidBills"):
                for k in ("total", "invoicetotal", "billtotal"):
                    if k in values:
                        require(amount(row.setdefault("amount",values[k])) == amount(values[k]),
                                at + " has conflicting document totals.")
        for entry in row.get("_tracking", []):
            registry = groups.setdefault("_trackingIdentities", {})
            cat, opt = entry.get("TrackingCategoryID"), entry.get("TrackingOptionID")
            label, value = entry["Name"].casefold(), entry["Option"].casefold()
            for key, expected in ((("category",cat),label), (("name",label),cat),
                                  (("option",cat or label,opt),value), (("value",cat or label,value),opt)):
                if key[-1] and expected:
                    require(registry.setdefault(key,expected) == expected, at + " has conflicting tracking IDs.")


def delimiter(text, *, csv_checks=False):
    """Count fields in logical CSV records so punctuation inside quotes has no vote."""
    import csv
    from itertools import islice

    def score(sep):
        widths = Counter()
        try:
            reader = csv.reader(csv_lines(text), delimiter=sep, strict=True)
            for row in islice(reader, 64):
                if len(row) > 1:
                    widths[len(row)] += 1
        except csv.Error:
            return (-1, -1)
        return max(((count, width) for width, count in widths.items()), default=(0, 0))
    scores = {sep: score(sep) for sep in (",", ";", "\t")}
    best = max(scores, key=scores.get)
    # A broken multi-column CSV can appear valid if read as one column
    # with a different separator. Never silently discard the quote error.
    if csv_checks and scores[best][0] == 0 and any(n < 0 for n, _ in scores.values()):
        raise csv.Error("Malformed quoted field")
    return best


def padded_values(data, title, report, offset):
    """Restore display digits for Excel integer masks without rounding financial cells."""
    import io
    import re
    from openpyxl import load_workbook

    book = load_workbook(io.BytesIO(data), read_only=True, data_only=True, keep_links=False)
    try:
        top, left = offset or (0, 0)
        sheet = book[title]
        for i, row in enumerate(sheet.iter_rows(min_row=top+1, min_col=left+1,
                max_row=top+len(report), max_col=left+max(map(len,report)))):
            for j, cell in enumerate(row):
                fmt = cell.number_format or ""
                if (j < len(report[i]) and re.fullmatch("0{2,64}", fmt)
                        and type(cell.value) in (int, float) and cell.value >= 0
                        and int(cell.value) == cell.value):
                    report[i][j] = str(int(cell.value)).zfill(len(fmt))
    finally:
        book.close()
