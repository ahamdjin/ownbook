"""Reconcile named statement rows against dated postings, without creating postings."""
import calendar
import re
from bisect import bisect_left
from collections import Counter
from datetime import datetime

from migration import require
from .reference_fields import version
from preservation.reader import amount, original, report_title
from qbo_migration import dollars, token

REVENUE = {"OPERATING_REVENUE", "NON_OPERATING_REVENUE"}
PROFIT = REVENUE | {"OPERATING_EXPENSE", "DIRECT_EXPENSE", "OTHER_EXPENSE"}
CREDIT = REVENUE | {"PAYABLE", "CURRENT_LIABILITY", "NON_CURRENT_LIABILITY", "EQUITY"}


def collect(groups, title, rows, meta):
    if not meta or not meta.get("importChecks") or not rows:
        return
    hints = [token(report_title(title, meta))] + [token(" ".join(r)) for r in rows[:6] if sum(bool(c) for c in r) == 1]
    for hint in hints:
        if "balancesheet" in hint:
            kind = "Balance sheet"
        elif "profitandloss" in hint or "profitloss" in hint or "incomestatement" in hint:
            kind = "Profit and loss"
        else:
            continue
        groups.setdefault("_statements", []).append((title, kind, rows))
        return


def parse_date(label, order):
    label = label.replace(",", "").strip()
    for fmt in ("%Y-%m-%d", "%d/%m/%Y" if order == "DMY" else "%m/%d/%Y",
                "%B %d %Y", "%b %d %Y", "%d %B %Y", "%d %b %Y"):
        try:
            return datetime.strptime(label, fmt).date().isoformat()
        except ValueError:
            continue


def period(label, balance, order):
    clean = re.sub(r"^(as (of|at)|for the (month|year) ended)\s+", "", label.strip(), flags=re.I)
    for fmt in ("%B %Y", "%b %Y", "%Y-%m", "%b-%y"):
        try:
            start = datetime.strptime(clean, fmt).date()
            return start.isoformat(), start.replace(day=calendar.monthrange(start.year, start.month)[1]).isoformat()
        except ValueError:
            continue
    if balance:
        end = parse_date(clean, order)
        if end:
            return None, end
    if re.fullmatch(r"\d{4}", clean):
        return clean + "-01-01", clean + "-12-31"
    pair = re.split(r"\s+(?:-|to|–|—)\s+|[–—]", clean, flags=re.I)
    if len(pair) == 2:
        left, right = pair
        if re.fullmatch(r"\d{1,2},? \d{4}", right) and re.match(r"[a-zA-Z]+ ", left):
            right = left.split()[0] + " " + right
        if not re.search(r"\d{4}", left) and re.search(r"\d{4}$", right):
            left += " " + right[-4:]
        # QuickBooks labels a full-month P&L range "January - December 2026".
        # A missing first year means the same year, never an inferred rollover.
        if not balance and all(re.fullmatch(r"[A-Za-z]+ \d{4}", side) for side in (left, right)):
            first = period(left, False, order)
            last = period(right, False, order)
            if first and last and first[0] <= last[1]:
                return first[0], last[1]
            return None
        a, b = parse_date(left, order), parse_date(right, order)
        if a and b and a <= b:
            return a, b


def columns(rows, balance, order, meta=None):
    from .evidence import REPORT_METADATA
    default = None
    for i, row in enumerate(rows[:32]):
        values = [s for s in row if s]
        if version(meta) >= 7 and len(values) == 2 and token(values[0]) in REPORT_METADATA:
            # A four-digit company ID above the table is not a year heading.
            continue
        # CSV title rows sometimes have an unquoted comma before the year.
        # Do not misread that year as a standalone annual column.
        if len(values) > 1 and row[0] and re.fullmatch(r"\d{4}", values[-1]):
            combined = period(", ".join(values), balance, order)
            if combined:
                default = combined
                continue
        if len(values) == 1 and row[0]:
            default = period(values[0], balance, order) or default
            continue
        cols = {}
        for j, value in enumerate(row[1:], 1):
            dates = period(value, balance, order)
            if not dates and token(value) in ("total", "amount", "balance", "usd"):
                dates = default
            if dates:
                cols[j] = dates
        if cols:
            return i, cols
    return None, {}


# Short labels like "Feb 26" can mean a day or a month and year. If period()
# cannot resolve the label, never let a populated column pass as a note.
SHORT_PERIOD = re.compile(
    r"^(?:(?:as (?:of|at)\s+)?(?:" +
    "|".join(calendar.month_name[1:] + calendar.month_abbr[1:]) +
    r")[\s./-]+\d{1,2}|Q[1-4])$", re.I,
)


def statement_accounts(rows, names, *, nested):
    """Resolve Intuit's indented labels against the chart, independent of amounts."""
    parents = []
    # A report may include group headings without a posting account at
    # that level. Carry only paths that exist in the chart hierarchy.
    chart = sorted(names) if nested else []
    for index, row in enumerate(rows):
        if not row or not row[0]:
            continue
        label = row[0].strip()
        name = names.get(label.casefold())
        if nested:
            source = original(row[0])
            depth = len(source) - len(source.lstrip())
            while parents and parents[-1][0] >= depth:
                parents.pop()
            path = label.casefold()
            if parents:
                qualified = parents[-1][1] + ":" + path
                name = names.get(qualified, name)
                prefix = qualified + ":"
                pos = bisect_left(chart, prefix)
                if pos < len(chart) and chart[pos].startswith(prefix):
                    path = qualified
            parents.append((depth, path))
            # A section heading may repeat the first child account's name.
            if not any(row[1:]) and index + 1 < len(rows) and rows[index + 1]:
                child = original(rows[index + 1][0])
                if len(child) - len(child.lstrip()) > depth:
                    continue
        yield row, label, name


def compare(groups, meta, roles, postings):
    """Postings are (ISO date, account name, signed integer cents)."""
    if version(meta) >= 7:
        from .integrity import report_window
        meta = report_window(groups, meta)
    reports = groups.get("_statements", [])
    if not reports and not groups.get("_chartEvidence"):
        return []
    by_day = Counter()
    for date, account, value in postings:
        by_day[date, account] += value
    if groups.get("_chartEvidence"):
        closing = Counter()
        for (_, account), value in by_day.items():
            closing[account] += value
        for account, value, at in groups["_chartEvidence"]:
            expected = closing[account]
            require(account in roles and (expected == value or
                    roles[account] in CREDIT and -expected == value),
                    at + " closing balance differs from the journal. Check account and report dates.")
    names = {name.casefold(): name for name in roles}
    results = []
    for title, kind, rows in reports:
        balance = kind == "Balance sheet"
        header, cols = columns(rows, balance, meta.get("dateOrder"), meta)
        result = dict(file=title, statement=kind, checked=0, periods=[], unrecognized=[])
        results.append(result)
        strict = meta.get("evidenceVersion")
        if strict:
            from .evidence import accrual, row_values, scope
            accrual(rows, title, meta)
            require(cols, title + " needs a valid reporting period or dated columns.")
            layout_checks = version(meta) >= 8
            keys = [token(v) for v in rows[header]]
            for j, label in enumerate(rows[header][1:], 1):
                if j in cols or not any(j < len(row) and row[j] for row in rows[header+1:]):
                    continue
                if layout_checks:
                    require(label.strip(), f"{title} column {j+1} has values but no heading. Add a period or label.")
                if keys[j] in {"total","amount","balance","usd"}:
                    if balance:
                        cols[j] = None, max(end for _,end in cols.values())
                    else:
                        cols[j] = min(start for start,_ in cols.values()), max(end for _,end in cols.values())
                elif re.search(r"\d{4}|\d+[/-]\d+", label) or (layout_checks and SHORT_PERIOD.fullmatch(label.strip())):
                    raise ValueError(title + " has an invalid date column: " + label)
            # Keep distinct dates like 1/11 and 11/1 distinct even when token()
            # removes their separators. Every dated value is compared below.
            evidence_keys = ["" if j in cols else k for j, k in enumerate(keys)]
            for i, row in enumerate(rows[header+1:], header+2):
                at = f"{title} row {i}"
                if layout_checks and row and not row[0].strip():
                    require(not any(j < len(row) and row[j].strip() for j in cols),
                            at + " has a statement value without an account or total label.")
                values = (row_values(evidence_keys, row, at) if version(meta) >= 7
                          else {k:v for k,v in zip(keys,row) if v})
                scope(meta, values, at)
            for start, end in cols.values():
                require((start or end) >= (meta.get("from") or "0001-01-01") and
                        end <= (meta.get("through") or "9999-12-31"),
                        title + " includes a period outside the selected import dates.")
        if not cols:
            result["warning"] = "No dated columns found. Export with month and year headings."
            continue
        require(strict or not any("cash basis" in " ".join(r).casefold() for r in rows),
                title + " needs accrual basis.")
        require(len(cols) <= 120, title + " has too many periods. Split the report by year.")
        accounts = list(statement_accounts(rows[header+1:], names, nested=bool(meta.get("realm") and strict)))
        for j, (start, end) in cols.items():
            totals = Counter()
            for (date, account), value in by_day.items():
                if date <= end and (balance or date >= start):
                    totals[account] += value
            income = -sum(v for name, v in totals.items() if roles[name] in PROFIT)
            if balance:
                from .integrity import closed
                totals = closed(meta, end, roles, ((d, n, v) for (d, n), v in by_day.items()), totals)
                income = -sum(v for name, v in totals.items() if roles[name] in PROFIT)
                assets = sum(v for name, v in totals.items()
                             if roles[name] in {"BANK", "RECEIVABLE", "CURRENT_ASSET", "NON_CURRENT_ASSET"})
                debts = -sum(v for name, v in totals.items()
                             if roles[name] in {"PAYABLE", "CURRENT_LIABILITY", "NON_CURRENT_LIABILITY"})
                equity = income - sum(v for name, v in totals.items() if roles[name] == "EQUITY")
                summary = {"netincome": income, "currentyearearnings": income, "totalassets": assets, "totalliabilities": debts, "totalequity": equity,
                           "totalliabilitiesandequity": debts + equity, "totalliabilitiesequity": debts + equity}
            else:
                summary = {"netincome": income, "netprofit": income, "netprofitloss": income}
                if strict:
                    revenue = -sum(v for n,v in totals.items() if roles[n] == "OPERATING_REVENUE")
                    cost = sum(v for n,v in totals.items() if roles[n] == "DIRECT_EXPENSE")
                    expenses = sum(v for n,v in totals.items() if roles[n] == "OPERATING_EXPENSE")
                    summary.update(totalincome=revenue, totalrevenue=revenue, totalexpenses=expenses,
                                   grossprofit=revenue-cost, totalcostofgoodssold=cost,
                                   netoperatingincome=revenue-cost-expenses)
            seen = set()
            for row, raw, name in accounts:
                value = row[j] if j < len(row) else ""
                if not name and value and token(raw) in summary:
                    expected, actual = amount(value), summary[token(raw)]
                    require(actual == expected,
                            f"{title} · {raw} through {end} shows {dollars(expected)}. The journal gives {dollars(actual)}.")
                    result["checked"] += 1
                    seen.add(raw)
                    continue
                if not name:
                    if value and len(result["unrecognized"]) < 50 and raw not in result["unrecognized"]:
                        result["unrecognized"].append(raw)
                    continue
                role = roles[name]
                require((role in PROFIT) != balance, f"{title} has an unexpected account {name}. Check account types.")
                require(name not in seen, f"{title} repeats {name}. Use one row per account.")
                seen.add(name)
                actual = totals[name] * (-1 if role in CREDIT else 1)
                expected = amount(value)
                require(actual == expected,
                        f"{title} · {name} through {end} shows {dollars(expected)}. The journal gives {dollars(actual)}. Check dates and amounts.")
                result["checked"] += 1
            if seen:
                result["periods"].append(end if balance else f"{start} – {end}")
        if not result["checked"]:
            result["warning"] = "No matching account rows. Use the account names in your chart."
    return results
