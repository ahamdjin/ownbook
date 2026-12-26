"""Reconcile inventory value in QBO reports. Never infer unit costs or stock on hand."""

from collections import defaultdict
import re
from decimal import Decimal

from migration import cents, require
from qbo_reports import token

TYPES = {
    "inventoryqtyadjust": "InventoryAdjustment",
    "inventoryadjust": "InventoryAdjustment",
    "inventoryquantityadjustment": "InventoryAdjustment",
    "inventoryqtyadjustment": "InventoryAdjustment",
    "inventoryadjustment": "InventoryAdjustment",
    "inventorystartingvalue": "InventoryStartingValue",
}
SALES = {"Invoice", "CreditMemo", "SalesReceipt", "RefundReceipt"}


def sale_proof(controls, uid):
    qbo = controls.get("qbo", {})
    return qbo.get("inventory", {}).get("sales", {}).get(uid) or qbo.get("discountSales", {}).get(uid)


def sale_summary(proof):
    """Ledger legs include stock costs or discounts, not customer line items."""
    return [dict(description="Document amount", amount=proof["amount"])]


def money(value):
    return format(Decimal(value).scaleb(-2), ".2f")


def index(rows):
    out = {}
    for row in rows:
        uid = row.get("Id")
        if uid:
            require(uid not in out, "Repeated inventory source ID " + str(uid))
            out[uid] = row
    return out


def item_accounts(item, accounts):
    uid = item.get("Id", "")
    asset = (item.get("AssetAccountRef") or {}).get("value")
    require(
        item.get("Type") == "Inventory"
        and accounts.get(asset, {}).get("AccountType") == "Other Current Asset",
        f"Missing inventory asset mapping for item {uid}",
    )
    return asset, (item.get("ExpenseAccountRef") or {}).get("value")


def movements(entities, journal, ledger, txns):
    """Accept only independently paired, balanced, identifiable inventory movements."""
    evidence = {}
    groups = defaultdict(list)
    for line in journal:
        if token(line[2]) in TYPES:
            groups[line[0]].append(line)
    if not groups:
        return evidence
    matches = defaultdict(list)
    for line in ledger:
        if line[0] in groups:
            matches[line[0]].append(line)
    accounts = entities["Account"]
    details = index(entities["InventoryAdjustment"])
    items = index(entities["Item"])
    for uid, rows in groups.items():
        require(uid not in txns, "Conflicting inventory transaction ID " + uid)
        day, kind = rows[0][1], TYPES[token(rows[0][2])]
        paired = rows + matches[uid]
        require(
            all(r[1] == day and TYPES.get(token(r[2])) == kind for r in paired),
            "Inventory report type or date differs for " + uid,
        )
        refs = {r[6] for r in paired if r[6]}
        require(len(refs) <= 1, "Inventory document numbers differ for " + uid)
        ref = next(iter(refs), "")
        involved = {r[3] for r in rows}
        # Some Intuit ledgers label the opening inventory pair "Inventory Adjust".
        # Require item start-date evidence in addition to the paired reports and
        # opening equity test below. Never infer quantity or a missing adjustment.
        opening_pair = (
            uid not in details
            and all(token(r[2]) == "inventoryadjust" for r in paired)
            and any(
                item.get("Type") == "Inventory"
                and item.get("InvStartDate") == day
                and (item.get("AssetAccountRef") or {}).get("value") in involved
                for item in items.values()
            )
        )
        if kind == "InventoryAdjustment" and not opening_pair:
            obj = details.get(uid)
            require(
                obj
                and obj.get("TxnDate") == day
                and (not ref or ref == str(obj.get("DocNumber", "")).strip())
                and (obj.get("CurrencyRef") or {}).get("value", "USD") == "USD"
                and re.fullmatch(r"1(?:\.0+)?", str(obj.get("ExchangeRate", 1))),
                "Missing or conflicting inventory adjustment " + uid,
            )
            other = (obj.get("AdjustAccountRef") or {}).get("value")
            adjustment = accounts.get(other, {})
            opening = (
                adjustment.get("AccountType") == "Equity"
                and adjustment.get("AccountSubType") == "OpeningBalanceEquity"
                and obj.get("DocNumber") == "START"
            )
            require(
                opening or adjustment.get("AccountType")
                in ("Expense", "Other Expense", "Cost of Goods Sold"),
                "Review inventory adjustment account " + uid,
            )
            assets = set()
            for line in obj.get("Line", []):
                detail = line.get("ItemAdjustmentLineDetail", {})
                item_id = (detail.get("ItemRef") or {}).get("value")
                item = items.get(item_id, {})
                asset, _ = item_accounts(item, accounts)
                if opening:
                    require(item.get("InvStartDate") == day
                            and accounts[asset].get("AccountSubType") == "Inventory",
                            "Inventory opening date or account mismatch " + uid)
                assets.add(asset)
            require(
                assets
                and other in involved
                and involved - {other}
                and involved - {other} <= assets
                and (not opening or involved - {other} == assets),
                "Adjustment does not match inventory item accounts " + uid,
            )
        else:
            # No source document is implied by a report-only starting value.
            obj = {"TxnDate": day, "DocNumber": ref}
            assets = {
                k
                for k in involved
                if accounts[k].get("AccountSubType") == "Inventory"
                and accounts[k]["AccountType"] == "Other Current Asset"
            }
            equity = {
                k
                for k in involved
                if accounts[k].get("AccountSubType") == "OpeningBalanceEquity"
                and accounts[k]["AccountType"] == "Equity"
            }
            require(
                uid not in details
                and assets
                and equity
                and involved == assets | equity,
                "Review inventory starting value accounts " + uid,
            )
        change = sum(
            dr - cr for _, _, _, account, dr, cr, *_ in rows if account in assets
        )
        require(
            change
            and sum(r[4] for r in rows) == sum(r[5] for r in rows) == abs(change),
            "Mixed or unbalanced inventory movement " + uid,
        )
        evidence[uid] = dict(
            kind=kind,
            date=day,
            reference=ref,
            change=money(change),
            reportOnly=opening_pair or kind == "InventoryStartingValue",
        )
        txns[uid] = (kind, obj)
    return evidence


def split_sale(uid, kind, obj, items, accounts, chart, lines):
    """Require explicit item mappings and a matching pair of extra cost postings."""
    assets, expenses = set(), set()
    for line in obj.get("Line", []):
        detail = line.get("SalesItemLineDetail") or {}
        item = items.get((detail.get("ItemRef") or {}).get("value"), {})
        if item.get("Type") != "Inventory":
            continue
        asset, expense = item_accounts(item, accounts)
        require(
            accounts.get(expense, {}).get("AccountType") == "Cost of Goods Sold",
            "Missing cost of goods sold mapping for " + uid,
        )
        if asset in chart and expense in chart:
            assets.add(chart[asset])
            expenses.add(chart[expense])
    amount = cents(str(obj["TotalAmt"]))
    discounts = defaultdict(int)
    for line in obj.get("Line", []):
        if line.get("DetailType") != "DiscountLineDetail":
            continue
        ref = line["DiscountLineDetail"].get("DiscountAccountRef", {}).get("value")
        value = cents(str(line["Amount"]))
        require(ref in chart and accounts[ref]["AccountType"] == "Income" and value > 0,
                "Review discount account for " + uid)
        discounts[chart[ref]] += value
    cost = sum(r[4] for r in lines) - amount - sum(discounts.values())
    proof = dict(
        kind=kind,
        amount=money(amount),
        cost=money(cost),
        **({"discounts": [[name, money(v)] for name, v in sorted(discounts.items())]} if discounts else {}),
        assets=sorted(assets),
        expenses=sorted(expenses),
    )
    verify_sale(uid, proof, [(chart[r[3]], r[4] - r[5]) for r in lines])
    return proof


def verify_sale(uid, proof, postings):
    """Check sale or return amount independently from the total debits."""
    amount, cost = cents(proof["amount"]), cents(proof["cost"])
    plus = proof["kind"] in ("Invoice", "SalesReceipt")
    assets, expenses = set(proof["assets"]), set(proof["expenses"])
    discounts = proof.get("discounts", [])
    discount = 0
    for account, value in discounts:
        parts = [v for name, v in postings if name == account]
        expected = cents(value)
        require(expected > 0 and account not in assets | expenses
                and sum(parts) == (expected if plus else -expected)
                and sum(map(abs, parts)) == expected, "Discount postings disagree for " + uid)
        discount += expected
    asset = [value for name, value in postings if name in assets]
    expense = [value for name, value in postings if name in expenses]
    require(
        proof["kind"] in SALES
        and amount > 0
        and (cost > 0 or (cost == 0 and discount > 0))
        and assets.isdisjoint(expenses)
        and sum(v for _, v in postings if v > 0) == amount + cost + discount
        and sum(asset) == (-cost if plus else cost)
        and sum(expense) == -sum(asset)
        and sum(map(abs, asset)) == sum(map(abs, expense)) == cost,
        "Inventory cost postings disagree with the document or item accounts for "
        + uid,
    )
    return amount
