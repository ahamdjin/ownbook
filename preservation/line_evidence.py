"""Independent checks for manual line extensions and separately posted tax."""
from decimal import Decimal, ROUND_HALF_UP, localcontext
import re

from migration import require
from preservation.reader import amount
from qbo_reports import token


def number(value, at):
    value = str(value).strip()
    require(len(value) <= 32 and re.fullmatch(
        r"-?\$?(?:(?:\d+|\d{1,3}(?:,\d{3})+)(?:\.\d*)?|\.\d+)", value),
        at + " needs a numeric quantity, unit price or discount.")
    return Decimal(value.replace(",", "").replace("$", ""))


def product_rate(value, at):
    """Catalog rates allow four decimals. Posted journal amounts still require exact cents."""
    if not value:
        # OwnBook uses a zero default for variable-rate items. A posted line
        # requires an actual positive amount. Preserve the blank original.
        return "0"
    rate = number(value, at)
    require(0 <= rate < 10**9 and rate == rate.quantize(Decimal("0.0001")),
            at + " needs a nonnegative unit price with at most four decimal places.")
    return format(rate, ".4f" if rate * 100 != (rate * 100).to_integral_value() else ".2f")


def extension(qty, price, line, rate, discount, at):
    """Compare integer cents after multiplying full precision units and applying discounts."""
    if qty:
        number(qty, at)
    if price:
        number(price, at)
    if rate:
        require(0 <= number(rate.removesuffix("%"), at) <= 100, at + " has an invalid discount rate.")
    if discount:
        require(amount(discount) >= 0, at + " has a negative discount.")
    if not qty or not price:
        return
    with localcontext() as ctx:
        ctx.prec = 110
        gross = number(qty, at) * number(price, at)
        percent = number(rate.removesuffix("%"), at) if rate else Decimal(0)
        require(0 <= percent <= 100, at + " has an invalid discount rate.")
        reduction = gross * percent / 100
        if discount:
            explicit = amount(discount)
            require(not rate or round_cents(reduction) == explicit,
                    at + " has conflicting discounts.")
            reduction = Decimal(explicit) / 100
        value = round_cents(gross - reduction)
        require(line is None or value == amount(line),
                at + " quantity, unit price and discount do not match the line amount.")
        return value


def round_cents(value):
    return int((value * 100).to_integral_value(rounding=ROUND_HALF_UP))


def tax_account(account):
    """Do not infer a tax control from the amount left over after matching sales."""
    role = token(account.get("SystemAccount") or account.get("AccountSubType") or "")
    label = token(account["Name"])
    kind = account.get("Type") or account.get("AccountType")
    return kind in {"CURRENT", "CURRLIAB", "LIABILITY", "Other Current Liability", "Other Current Asset"} and (
        role in {"gst", "vat", "tax", "salestax", "salestaxpayable", "taxpayable"} or
        re.fullmatch(r"(?:input|output)?(?:sales|purchase|use)?(?:tax|gst|hst|vat|gstvat|gsthst)(?:payable|receivable|control|collected|paid|onpurchases|onsales)?", label)
    )


def quickbooks_line(row, at, *, summary=False):
    quantity = row.get("quantity") or row.get("qty")
    price = row.get("price") or row.get("unitamount")
    tax = amount(row.get("taxamount", ""))
    explicit = row.get("lineamount")
    calculated = extension(quantity, price, explicit, row.get("discountrate") or row.get("discount"),
                           row.get("discountamount"), at)
    value = amount(explicit) if explicit else calculated
    if summary and value is not None and row.get("amount"):
        require(amount(row["amount"]) in (value, value + tax),
                at + " line amount and tax disagree with the document amount.")
    return value


def quickbooks_postings(rows, batch, chart, kind, where):
    """Keep report evidence independent of the imported debits and credits."""
    direction = {"Invoice": -1, "SalesReceipt": -1, "Bill": 1, "Purchase": 1,
                 "CreditMemo": 1, "RefundReceipt": 1, "VendorCredit": -1}.get(kind)
    if not direction:
        return
    posted_tax = 0
    for _, _, _, name, dr, cr, *_ in batch:
        if tax_account(chart[name]):
            posted_tax += direction * (dr - cr)
    for index, (_, _, _, name, dr, cr, *_) in enumerate(batch):
        row = rows[index]
        for source in (row, row.get("_ledger", {})):
            if not source:
                continue
            at = where(row)
            line = quickbooks_line(source, at)
            tax = amount(source.get("taxamount", ""))
            if line is not None and chart[name]["AccountType"] not in (
                    "Accounts Receivable", "Accounts Payable", "Bank", "Credit Card"):
                require(abs(dr-cr) in (abs(line), abs(line-tax)),
                        at + " line amount differs from the journal posting.")
    for group in (rows, [r.get("_ledger", {}) for r in rows]):
        amounts = [amount(r["taxamount"]) for r in group if r.get("taxamount")]
        if amounts:
            require(sum(amounts) == posted_tax, where(rows[0]) + " tax differs from the tax account posting.")
    return posted_tax
