from datetime import datetime
from decimal import Decimal as D

from python_accounting.database.engine import engine
from python_accounting.database.session import get_session
from python_accounting.models import (
    Account,
    Assignment,
    Base,
    Currency,
    Entity,
    LineItem,
)
from python_accounting.transactions import ClientInvoice, ClientReceipt

Base.metadata.create_all(engine)
s = get_session(engine)
e = Entity(name="Local Test")
s.add(e)
s.commit()
c = Currency(name="US Dollars", code="USD", entity_id=e.id)
s.add(c)
s.commit()
bank, ar, rev = [
    Account(
        name=n,
        account_type=getattr(Account.AccountType, n),
        currency_id=c.id,
        entity_id=e.id,
    )
    for n in ["BANK", "RECEIVABLE", "OPERATING_REVENUE"]
]
s.add_all([bank, ar, rev])
s.commit()


def post(cls, account, amt, day):
    t = cls(
        narration=cls.__name__,
        transaction_date=datetime(2026, 12, day),
        account_id=ar.id,
        entity_id=e.id,
    )
    s.add(t)
    s.flush()
    l = LineItem(
        narration="test",
        account_id=account.id,
        amount=D(amt),
        quantity=1,
        entity_id=e.id,
    )
    s.add(l)
    s.flush()
    t.line_items.add(l)
    s.add(t)
    t.post(s)
    s.commit()
    return t


inv = post(ClientInvoice, rev, "4500", 2)
pay = post(ClientReceipt, bank, "3000", 5)


def apply(p, t, amt):
    a = Assignment(
        assignment_date=datetime(2026, 12, 5),
        transaction_id=p.id,
        assigned_id=t.id,
        assigned_type=t.__class__.__name__,
        entity_id=e.id,
        amount=D(amt),
    )
    s.add(a)
    s.commit()


apply(pay, inv, "3000")
print(
    "cleared",
    inv.cleared(s),
    "receipt left",
    pay.balance(s),
    "invoice balance",
    inv.amount - inv.cleared(s),
)
try:
    apply(pay, inv, "0.01")
except Exception as err:
    assert type(err).__name__ == "InsufficientBalanceError"
    print(type(err).__name__, str(err)[:90])
    s.rollback()
else:
    raise AssertionError("exhausted receipt reused")
assert inv.amount - inv.cleared(s) == 1500 and pay.balance(s) == 0
print("after", inv.amount - inv.cleared(s), pay.balance(s))
print("before payment", inv.cleared(s, datetime(2026, 12, 4)))
inv2 = post(ClientInvoice, rev, "2350.00", 3)
payment2 = post(ClientReceipt, bank, "2000.01", 5)
apply(payment2, inv, "1500")
apply(payment2, inv2, "500.01")
print(
    "after split",
    inv.amount - inv.cleared(s),
    inv2.amount - inv2.cleared(s),
    payment2.balance(s),
)
from python_accounting.reports import TrialBalance

print(TrialBalance(s))
from python_accounting.models import Ledger

before = s.query(Ledger).count()
t = ClientInvoice(
    narration="Replay",
    transaction_date=datetime(2026, 12, 7),
    account_id=ar.id,
    entity_id=e.id,
)
s.add(t)
s.flush()
l = LineItem(
    narration="testing rollback",
    account_id=rev.id,
    amount=D("1.23"),
    quantity=1,
    entity_id=e.id,
)
s.add(l)
s.flush()
t.line_items.add(l)
s.add(t)
t.post(s)
s.rollback()
print("ledger rows before posting and after rollback", before, s.query(Ledger).count())

assert (
    inv.amount - inv.cleared(s),
    inv2.amount - inv2.cleared(s),
    payment2.balance(s),
) == (0, D("1849.99"), 0)
assert before == 8 and s.query(Ledger).count() == 10, (
    "check whether default rollback behavior changed"
)
