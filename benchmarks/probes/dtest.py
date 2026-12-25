from django.conf import settings

settings.configure(
    SECRET_KEY="local-test",
    DATABASES={"default": {"ENGINE": "django.db.backends.sqlite3", "NAME": ":memory:"}},
    INSTALLED_APPS=[
        "django.contrib.auth",
        "django.contrib.contenttypes",
        "django_ledger",
    ],
    USE_TZ=True,
    TIME_ZONE="UTC",
)
import django

django.setup()
from django.core.management import call_command

call_command("migrate", verbosity=0)
from datetime import date
from decimal import Decimal as D

from django.contrib.auth import get_user_model
from django_ledger.models import (
    EntityModel,
    InvoiceModel,
    ItemTransactionModel,
    TransactionModel,
)

user = get_user_model().objects.create_user(username="test")
co = EntityModel.create_entity(
    name="Local Test", use_accrual_method=True, admin=user, fy_start_month=1
)
co.populate_default_coa(activate_accounts=True)
cust = co.create_customer({"customer_name": "Juniper Studio"})
from django_ledger.io import roles
from django_ledger.models import ItemModel

cogs = (
    co.get_coa_accounts(active=True)
    .filter(role__in=roles.GROUP_COGS)
    .is_role_default()
    .order_by("code")
)
print("COGS roles", list(cogs.values_list("code", "name")))
service = ItemModel(
    entity=co,
    name="Consulting",
    uom=co.create_uom("Hour", "hr"),
    item_role=ItemModel.ITEM_ROLE_SERVICE,
    item_type=ItemModel.ITEM_TYPE_LABOR,
    earnings_account=co.get_coa_accounts(active=True)
    .filter(role=roles.INCOME_OPERATIONAL)
    .is_role_default()
    .get(),
    cogs_account=cogs[1],
)
service.clean()
service.clean_fields()
service.save()
day = date(2026, 12, 2)
inv = co.create_invoice(
    customer_model=cust, terms=InvoiceModel.TERM_CHOICES_VALID[0], date_draft=day
)
line = ItemTransactionModel(
    invoice_model=inv, item_model=service, quantity=D("1"), unit_cost=D("4500")
)
line.full_clean()
line.save()
inv.update_amount_due(itemtxs_qs=[line])
inv.full_clean()
inv.save()
inv.mark_as_review(commit=True, date_in_review=day)
inv.mark_as_approved(
    entity_slug=co.slug, user_model=user, commit=True, date_approved=day
)


def report():
    inv.refresh_from_db()
    print(
        inv.amount_due,
        inv.amount_paid,
        inv.amount_receivable,
        inv.invoice_status,
        list(
            TransactionModel.objects.values_list(
                "account__name", "amount", "tx_type", "journal_entry__posted"
            )
        ),
    )


report()
from django.db import transaction

before = TransactionModel.objects.count()
try:
    with transaction.atomic():
        inv.make_payment(
            payment_amount=D("3000"), payment_date=date(2026, 12, 5), commit=True
        )
        print("inside batch", TransactionModel.objects.count())
        raise RuntimeError("simulated interruption")
except RuntimeError as ex:
    assert str(ex) == "simulated interruption"
inv.refresh_from_db()
print("rollback", before, TransactionModel.objects.count(), inv.amount_paid)
assert before == TransactionModel.objects.count() and inv.amount_paid == 0
inv.make_payment(payment_amount=D("3000"), payment_date=date(2026, 12, 5), commit=True)
report()
try:
    inv.make_payment(
        payment_amount=D("1500.01"), payment_date=date(2026, 12, 6), commit=True
    )
except Exception as e:
    assert type(e).__name__ == "InvoiceModelValidationError"
    print(type(e).__name__, str(e)[:100])
else:
    raise AssertionError("overpayment accepted")
report()
assert inv.amount_paid == 3000 and inv.amount_receivable == 1500
inv.make_payment(payment_amount=D("1500"), payment_date=date(2026, 12, 6), commit=True)
report()
assert inv.amount_receivable == 0 and not inv.is_paid()
print("paid?", inv.is_paid(), inv.date_paid)
print("before finalize", TransactionModel.objects.count())
inv.mark_as_paid(
    entity_slug=co.slug, user_model=user, date_paid=date(2026, 12, 6), commit=True
)
inv.refresh_from_db()
print(
    "explicit finalize", inv.is_paid(), inv.date_paid, TransactionModel.objects.count()
)

assert inv.is_paid() and TransactionModel.objects.count() == 6
