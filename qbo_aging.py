"""Independent, dated checks on open QuickBooks balances. Never create postings."""

from collections import Counter
from decimal import Decimal

from migration import cents, require
from qbo_reports import explicit_empty, report_cents, sections, token

SIDES = {
    "Customer": (
        "AgedReceivables",
        "AgedReceivableDetail",
        {"Invoice": 1, "Payment": -1, "CreditMemo": -1},
    ),
    "Vendor": (
        "AgedPayables",
        "AgedPayableDetail",
        {"Bill": 1, "BillPayment": -1, "VendorCredit": -1},
    ),
}
REPORTS = {r for summary, detail, _ in SIDES.values() for r in (summary, detail)}


def params(name, end):
    # AP Detail accepts accounting_method instead of aging_method.
    return (
        dict(report_date=end, accounting_method="Accrual")
        if name == "AgedPayableDetail"
        else dict(report_date=end, aging_method="Report_Date")
    )


def money(n):
    return format(Decimal(n).scaleb(-2), ".2f")


def dated(report, name, end):
    h = report["Header"]
    require(
        h["ReportName"] == name
        and h["Currency"] == "USD"
        and h.get("ReportBasis", "Accrual").lower() == "accrual",
        "Check the report name, currency and accounting basis.",
    )
    require(h.get("EndPeriod") == end, "The report ends on a different date.")
    require(
        not any(
            h.get(key)
            for key in (
                "Customer",
                "Vendor",
                "Department",
                "Class",
                "Account",
                "Employee",
                "Location",
            )
        ),
        "The report has a filter.",
    )
    for opt in h.get("Option", []):
        key = token(opt["Name"])
        if key == "reportdate":
            require(opt["Value"] == end, "The report date differs from the cutoff.")
        elif key == "agingmethod":
            require(
                token(opt["Value"]) == "reportdate",
                "The aging method uses a different date.",
            )
        elif key in (
            "customer",
            "vendor",
            "department",
            "class",
            "account",
            "location",
            "pastdue",
            "startduedate",
            "endduedate",
        ):
            require(not opt.get("Value"), "The report has a filter.")
    return explicit_empty(report)


class InconsistentTotals(ValueError):
    pass


def read_summary(report, role, end):
    if dated(report, SIDES[role][0], end):
        return {}
    columns = report["Columns"]["Column"]
    require(
        len(columns) >= 3
        and token(columns[0]["ColType"]) == role.lower()
        and all(c.get("ColType") == "Money" for c in columns[1:])
        and token(columns[-1]["ColTitle"]) == "total",
        "Aging summary columns need review.",
    )
    by_party = {}
    buckets = [0] * (len(columns) - 1)

    def values(cells):
        require(
            len(cells) == len(columns) and cells[-1].get("value") not in ("", None),
            "An aging total is missing.",
        )
        amounts = [report_cents(c.get("value") or "0") for c in cells[1:]]
        if sum(amounts[:-1]) != amounts[-1]:
            raise InconsistentTotals("Aging periods disagree with the row total.")
        return amounts

    rows = report["Rows"].get("Row", [])
    for _, cells in sections(rows):
        amounts = values(cells)
        uid = cells[0].get("id")
        require(
            isinstance(uid, str) and uid and uid not in by_party,
            "Missing or repeated party ID in the aging summary.",
        )
        by_party[uid] = amounts[-1]
        buckets = [a + b for a, b in zip(buckets, amounts)]
    totals = [r["Summary"]["ColData"] for r in rows if r.get("group") == "GrandTotal"]
    require(
        len(totals) == 1 and by_party, "Aging summary lacks a checkable grand total."
    )
    if values(totals[0]) != buckets:
        raise InconsistentTotals("Aging totals disagree with the party rows.")
    return by_party


def read_detail(report, role, end):
    if dated(report, SIDES[role][1], end):
        return {}, True
    cols = report["Columns"]["Column"]
    fields = {}
    for i, c in enumerate(cols):
        names = [
            m.get("Value", "")
            for m in c.get("MetaData", [])
            if m.get("Name") == "ColKey"
        ]
        keys = {token(n) for n in names + [c.get("ColTitle", ""), c.get("ColType", "")]}
        for label, allowed in (
            ("kind", {"txntype", "transactiontype"}),
            (
                "party",
                {"custname", "customer", "client"}
                if role == "Customer"
                else {"vendname", "vendor"},
            ),
            ("balance", {"openbalance", "openbal", "openamt", "openamount"}),
        ):
            if keys & allowed:
                require(label not in fields, "Ambiguous aging detail columns.")
                fields[label] = i
    require(
        "kind" in fields and "party" in fields,
        "Transaction or party IDs unavailable in this report.",
    )
    items = {}
    for _, cells in sections(report["Rows"].get("Row", [])):
        require(len(cells) == len(cols), "Unexpected aging detail row.")
        kind = cells[fields["kind"]]
        uid = kind.get("id")
        party = cells[fields["party"]].get("id")
        require(
            isinstance(uid, str)
            and isinstance(party, str)
            and uid
            and party
            and uid not in items,
            "Missing or repeated transaction IDs in aging detail.",
        )
        kind_name = token(kind["value"])
        require(
            kind_name in {token(k) for k in SIDES[role][2]},
            "Unsupported transaction type in aging detail.",
        )
        amount = (
            report_cents(cells[fields["balance"]]["value"])
            if "balance" in fields
            else None
        )
        items[uid] = (kind_name, party, amount)
    require(items, "No explicit empty report or identifiable open documents.")
    return items, "balance" in fields


def compare(docs, source, reports):
    """Compare by stable ID, using signed open balances including unused credits."""
    result = {}
    end = source["through"]
    for role, (summary, detail, signs) in SIDES.items():
        expected = Counter()
        items = {}
        for uid, d in docs.items():
            kind = d["kind"]
            if kind not in signs:
                continue
            net = signs[kind] * cents(d.get("balance", d.get("unapplied")))
            if net:
                expected[d["party_id"]] += net
                items[uid] = (token(kind), d["party_id"], net)
        side = result[role] = dict(
            asOf=end, net=money(sum(expected.values())), openDocuments=len(items)
        )
        for name, mode, parser in (
            (summary, "summary", read_summary),
            (detail, "detail", read_detail),
        ):
            report = reports.get(name)
            if report is None:
                side[mode] = dict(
                    state="unchecked", reason="Report missing or incomplete."
                )
                continue
            try:
                parsed = parser(report, role, end)
            except InconsistentTotals as exc:
                side[mode] = dict(state="mismatch", reason=str(exc))
                continue
            except (
                KeyError,
                TypeError,
                AttributeError,
                ValueError,
                IndexError,
                ArithmeticError,
            ) as exc:
                side[mode] = dict(
                    state="unchecked",
                    reason=str(exc)
                    if type(exc) is ValueError
                    else "Unexpected aging report format.",
                )
                continue
            if mode == "summary":
                bad = sorted(
                    uid
                    for uid in set(parsed) | set(expected)
                    if parsed.get(uid, 0) != expected[uid]
                )
                check = dict(
                    state="matched",
                    parties=len(parsed),
                    reported=money(sum(parsed.values())),
                )
            else:
                actual, with_amounts = parsed
                bad = sorted(
                    uid
                    for uid in set(actual) | set(items)
                    if uid not in items
                    or uid not in actual
                    or actual[uid][:2] != items[uid][:2]
                    or (with_amounts and actual[uid][2] != items[uid][2])
                )
                check = dict(
                    state="matched" if with_amounts else "ids-only",
                    documents=len(actual),
                )
            if bad:
                check.update(state="mismatch", differences=bad)
                if mode == "summary":
                    check["rows"] = [
                        dict(
                            id=uid,
                            local=money(expected[uid]),
                            reported=money(parsed.get(uid, 0)),
                        )
                        for uid in bad
                    ]
                else:

                    def describe(item):
                        if item:
                            return dict(
                                kind=item[0],
                                party=item[1],
                                balance=money(item[2]) if item[2] is not None else None,
                            )

                    check["rows"] = [
                        dict(
                            id=uid,
                            local=describe(items.get(uid)),
                            reported=describe(actual.get(uid)),
                        )
                        for uid in bad
                    ]
            side[mode] = check
    return result


class Conflict(ValueError):
    def __init__(self, result, message):
        self.result = result
        super().__init__(message)


def enforce(result):
    for role, side in result.items():
        for mode in ("summary", "detail"):
            mismatch = side[mode].get("differences")
            if not mismatch and side[mode]["state"] == "mismatch":
                raise Conflict(result, role + " · " + side[mode]["reason"])
            if mismatch:
                target = "party" if mode == "summary" else "transaction"
                raise Conflict(
                    result,
                    f"{role} aging {mode} disagrees with open balances for {target} ID {', '.join(mismatch[:5])}. Review the source report as of {side['asOf']}.",
                )
