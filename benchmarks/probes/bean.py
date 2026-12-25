from decimal import Decimal

from beancount import loader
from beancount.core.data import Transaction

book = """
2026-01-01 open Assets:Bank USD
2026-01-01 open Assets:Receivable USD
2026-01-01 open Income:Services USD
2026-12-02 * "Invoice" ^inv-1
  Assets:Receivable  4500.00 USD
  Income:Services   -4500.00 USD
2026-12-05 * "Receipt" ^inv-1
  Assets:Bank        3000.00 USD
  Assets:Receivable -3000.00 USD
"""
check = "2026-12-06 balance Assets:Receivable 1500.00 USD\n"
items, errors, _ = loader.load_string(book + check)
assert not errors, errors
print("Partial payment, 1500.00 USD remaining, verified by balance directive.")
_, errors, _ = loader.load_string(book.replace("-3000.00", "-3000.01"))
assert errors, "unbalanced payment passed"
print("Unbalanced by one cent rejected", type(errors[0]).__name__)
for mode, raw in [
    ("Wrong invoice link", book.replace('Receipt" ^inv-1', 'Receipt" ^inv-2') + check),
    (
        "Repeated balanced invoice",
        book + book[book.index("2026-12-02") : book.index("2026-12-05")],
    ),
    ("Overpayment by one cent", book.replace("3000.00", "4500.01")),
]:
    items, errors, _ = loader.load_string(raw)
    amount = sum(
        p.units.number
        for t in items
        if isinstance(t, Transaction)
        for p in t.postings
        if p.account == "Assets:Receivable"
    )
    print(mode, "errors", len(errors), "receivable", amount)
    assert not errors, errors
    if mode.startswith("Overpayment"):
        assert amount == Decimal("-0.01")
