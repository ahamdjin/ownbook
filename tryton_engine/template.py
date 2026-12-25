"""Provision an empty, local USD Tryton company once for database cloning."""

import os
from decimal import Decimal
from proteus import Model, Wizard, config

cfg = config.set_trytond(
    database="la_template", config_file=os.environ["TRYTOND_CONFIG"]
)
get = Model.get
Currency = get("currency.currency")
Party = get("party.party")
Company = get("company.company")
if not Company.find([]):
    usd = Currency(name="US Dollar", symbol="$", code="USD", rounding=Decimal("0.01"))
    usd.save()
    owner = Party(name="OwnBook")
    owner.save()
    wizard = Wizard("company.company.config")
    wizard.execute("company")
    wizard.form.party = owner
    wizard.form.currency = usd
    wizard.execute("add")
    cfg._context = get("res.user").get_preferences(True, {})
(company,) = Company.find([])
assert company.currency.code == "USD"
assert not get("account.move").find([], limit=1)
print("Empty company ready", company.id)
