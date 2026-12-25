"""Cross-check the posted fiscal years against Tryton's native General Ledger model."""

from collections import Counter
from trytond.transaction import Transaction


def check(get, data):
    expected = Counter()
    codes = {a["id"]: str(a["code"]) for a in data["accounts"]}
    for row in data["entries"]:
        year = int(row["day"][:4])
        for aid, value in row["lines"]:
            expected[year, codes[aid], value > 0] += abs(value)
    actual = Counter()
    years = {}
    for fiscal in get("account.fiscalyear").search([]):
        year = fiscal.start_date.year
        with Transaction().set_context(fiscalyear=fiscal.id, posted=True):
            total = 0
            for entry in get("account.general_ledger.account").search([]):
                debit, credit = entry.debit * 100, entry.credit * 100
                actual[year, entry.account.code, True] += debit
                actual[year, entry.account.code, False] += credit
                total += debit
            years[str(year)] = int(total)
    if actual != expected:
        raise ValueError("Tryton general ledger and workspace differ")
    return {
        "yearlyDebitCents": years,
        "matchedAccounts": len(codes),
        "postedMoves": len(data["entries"]),
    }
