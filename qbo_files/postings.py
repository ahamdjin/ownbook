"""Keep report-only postings and document values distinct. No online lookups."""

from collections import Counter, defaultdict

from migration import require
from qbo_inventory import verify_sale
from qbo_migration import dollars, token
from preservation.reader import amount, day


def paired_rows(groups):
    """Only exclude nonmonetary markers confirmed independently by both reports."""
    from .normalize import journal_rows, total, where

    def markers(rows, journal):
        result, zeros = [], Counter()
        first = {}
        for row in rows:
            if total(row):
                first = {}
                result.append(row)
                continue
            if row.get("date"):
                first = row
            kind = token(first.get("type", ""))
            zero = not any(amount(row.get(k, "")) for k in ("debit", "credit", "amount"))
            inventory = kind == "inventoryadjust" and first.get("ref") == "START"
            payment = kind in {"payment", "billpayment"} and first.get("name")
            if zero and (inventory or payment) and (journal or row.get("date")):
                require(not row.get("id") and not first.get("id"), where(row) + " requires review.")
                zeros[day(first["date"]), kind, first.get("ref", ""), first.get("name", ""),
                      row.get("account", ""), row.get("memo", "")] += 1
            else:
                if journal and inventory and not row.get("date"):
                    row = dict(row, date=first["date"], type=first["type"], ref=first["ref"])
                result.append(row)
        return result, zeros

    journal, left = markers(journal_rows(groups["Journal"]), True)
    ledger, right = markers(groups["GeneralLedger"], False)
    require(left == right, "Zero-value payment or inventory lines differ between Journal and General Ledger.")
    credits = {(token(r.get("type", "")), r.get("name")) for r in journal}
    for (_, kind, _, party, _, _) in left:
        if kind != "inventoryadjust":
            credit = "creditmemo" if kind == "payment" else "vendorcredit"
            require((credit, party) in credits,
                    "A zero payment needs a matching credit for the same contact.")
    return journal, dict(groups, GeneralLedger=ledger), sum(left.values())


def evidence(batch, account, complete):
    """Use Account List types and separately reconciled GL amounts, never product guesses."""
    uid, dt, kind, _, _, _, ref, *_ = batch[0]
    gross = sum(r[4] for r in batch)
    values = defaultdict(int)
    for row in batch:
        values[row[3]] += row[4] - row[5]

    def names(role, subtype=None):
        return sorted(n for n in values if account[n]["AccountType"] == role
                      and (not subtype or account[n].get("AccountSubType") == subtype))

    def net(names):
        return sum(values[n] for n in names)

    if kind in ("SalesTaxPayment", "InventoryAdjustment"):
        require(complete, "Include the full General Ledger and Trial Balance for tax and inventory postings.")
        proof = dict(kind=kind, date=dt, reference=ref, reportOnly=True)
        if kind == "SalesTaxPayment":
            require(len(batch) == 2 and net(names("Bank")) == -gross
                    and net(names("Other Current Liability", "salestaxpayable")) == gross,
                    "Check the bank and Sales Tax Payable accounts in the Account List.")
        else:
            change = net(names("Other Current Asset", "inventory"))
            require(ref == "START" and abs(change) == gross and
                    net(names("Equity", "openingbalanceequity")) == -change,
                    "Check the inventory starting value and opening equity accounts.")
            proof["change"] = dollars(change)
            # The normalized InventoryAdjustment record already represents this row.
            proof["reportOnly"] = False
        return gross, proof
    if kind not in ("Invoice", "CreditMemo", "SalesReceipt", "RefundReceipt"):
        return gross, None
    direction = 1 if kind in ("Invoice", "SalesReceipt") else -1
    expenses = names("Cost of Goods Sold")
    assets = names("Other Current Asset", "inventory")
    discounts = [[n, dollars(values[n] * direction)] for n in names("Income", "discountsrefundsgiven")]
    cost = direction * net(expenses)
    if not (expenses or assets or discounts):
        return gross, None
    require(complete, "Include the General Ledger and Trial Balance to verify inventory and discounts.")
    face = gross - cost - direction * net(names("Income", "discountsrefundsgiven"))
    proof = dict(kind=kind, amount=dollars(face), cost=dollars(cost), assets=assets,
                 expenses=expenses, discounts=discounts)
    verify_sale(uid, proof, [(r[3], r[4] - r[5]) for r in batch])
    return face, proof


def revision_history(batches, rows, ids, roles):
    """Split only proven edits of one QBO document with a stable transaction ID."""
    from preservation.integrity import revisions
    from .normalize import ident

    history = {}
    for uid in list(batches):
        batch = batches[uid]
        kind = batch[0][2]
        if kind not in ("Invoice", "Bill") or uid not in ids:
            continue
        control = "RECEIVABLE" if kind == "Invoice" else "PAYABLE"
        sign = 1 if kind == "Invoice" else -1
        if not any(roles[r[3]] == control and (r[4]-r[5])*sign < 0 for r in batch):
            continue
        chunks, start, balance = [], 0, 0
        for i, r in enumerate(batch, 1):
            balance += r[4]-r[5]
            if not balance:
                chunks.append((start, i))
                start = i
        require(not balance and len(chunks) >= 3 and len({r[7] for r in batch if r[7]}) == 1,
                "Review revision history for " + uid)
        versions = [(batch[a][1], [(r[3], r[4]-r[5]) for r in batch[a:b]]) for a,b in chunks]
        revisions(versions, uid)
        require(all(sum(v for n, v in lines if roles[n] == control) * sign > 0
                    for _, lines in versions[::2]), "Invalid revision direction for " + uid)
        for a, b in chunks[:-1]:
            key = ident("Revision", f"{uid}:{a}")
            require(key not in batches, "Duplicate revision ID for " + uid)
            batches[key] = [(key, r[1], "JournalEntry", *r[3:]) for r in batch[a:b]]
            rows[key] = rows[uid][a:b]
            history[key] = uid
        start_index = chunks[-1][0]
        batches[uid] = batch[start_index:]
        rows[uid] = rows[uid][start_index:]
    return history
