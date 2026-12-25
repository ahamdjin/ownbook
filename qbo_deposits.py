"""Prove deposit composition without creating new postings or consuming invoice credit."""

from collections import Counter, defaultdict
from decimal import Decimal

from migration import require, cents
from qbo_reports import token


def money(value):
    return format(Decimal(value).scaleb(-2), ".2f")


def ref(record, field):
    obj = record.get(field)
    return obj.get("value") if isinstance(obj, dict) else None


def postings(entries):
    # A split may become several Python Accounting rows. Do not net the two
    # sides, which could conceal an unrelated debit and credit.
    result = Counter()
    for account, value in entries:
        if value:
            result[account, value > 0] += abs(value)
    return result


def verify(uid, proof, lines):
    expected = []
    net = cents(proof["amount"])
    total = 0
    for part in proof["parts"]:
        amount = cents(part["amount"])
        total += amount
        expected.append((part["account"], -amount))
    require(
        total == net and net >= 0, f"Deposit {uid} lines do not match the net amount"
    )
    expected.append((proof["destination"], net))
    require(
        postings(lines) == postings(expected),
        f"Deposit {uid} disagrees with the ledger by account or amount",
    )
    return net


def reconcile(entities, journal, chart, types):
    deposits = entities["Deposit"]
    if not deposits:
        return {}
    accounts = entities["Account"]
    lines = defaultdict(list)
    for uid, _, _, account, dr, cr, *_ in journal:
        lines[uid].append((account, dr - cr))
    sides = {uid: postings(items) for uid, items in lines.items()}
    used = set()
    result = {}
    for uid, obj in deposits.items():
        destination = ref(obj, "DepositToAccountRef")
        require(
            destination in chart
            and accounts[destination]["AccountType"] in ("Bank", "Other Current Asset"),
            f"Unknown destination account for deposit {uid}",
        )
        parts = []
        source_lines = obj.get("Line")
        require(
            isinstance(source_lines, list) and source_lines,
            f"Missing original lines for deposit {uid}",
        )
        for line in source_lines:
            require(
                isinstance(line, dict) and "Amount" in line,
                f"Missing line amount for deposit {uid}",
            )
            amount = cents(str(line["Amount"]))
            if not amount and not line.get("LinkedTxn"):
                continue
            detail = line.get("DepositLineDetail") or {}
            account = ref(detail, "AccountRef")
            links = line.get("LinkedTxn") or []
            part = dict(amount=money(amount), description=line.get("Description") or "")
            if links:
                require(
                    isinstance(links, list)
                    and len(links) == 1
                    and isinstance(links[0], dict)
                    and amount,
                    f"Ambiguous linked transaction on deposit {uid}",
                )
                link = links[0]
                kind = types.get(token(link.get("TxnType", "")))
                source = link.get("TxnId")
                original = (
                    entities.get(kind, {}).get(source)
                    if kind
                    in ("Payment", "SalesReceipt", "RefundReceipt", "JournalEntry")
                    else None
                )
                require(
                    original and source in sides,
                    f"Missing or unsupported funding transaction on deposit {uid}",
                )
                declared = ref(original, "DepositToAccountRef") or ref(
                    original, "DepositFromAccountRef"
                )
                candidates = [
                    acc
                    for (acc, positive), value in sides[source].items()
                    if positive == (amount > 0)
                    and value == abs(amount)
                    and accounts[acc].get("AccountType") == "Other Current Asset"
                    and (
                        accounts[acc].get("AccountSubType") == "UndepositedFunds"
                        or (acc == declared and not accounts[acc].get("AccountSubType"))
                    )
                    and (not declared or declared == acc)
                    and (not account or account == acc)
                ]
                require(
                    len(candidates) == 1,
                    f"Deposit {uid} does not match undeposited funds for {kind} {source}",
                )
                account = candidates[0]
                if kind != "JournalEntry":
                    require(
                        cents(str(original["TotalAmt"]))
                        == (amount if kind != "RefundReceipt" else -amount),
                        f"Deposit {uid} differs from {kind} {source}",
                    )
                identity = (source, account, amount > 0)
                require(
                    identity not in used,
                    f"{kind} {source} was linked to more than one deposit line",
                )
                used.add(identity)
                part.update(
                    sourceId=source, sourceEntity=kind, sourceLine=link.get("TxnLineId")
                )
            require(
                account in chart and account != destination,
                f"Missing or conflicting source account for deposit {uid}",
            )
            part["account"] = chart[account]
            parts.append(part)
        if cash := obj.get("CashBack"):
            account = ref(cash, "AccountRef")
            amount = cents(str(cash.get("Amount")))
            require(
                amount > 0 and account in chart and account != destination,
                f"Invalid cash back on deposit {uid}",
            )
            parts.append(
                dict(
                    account=chart[account],
                    amount=money(-amount),
                    description="Cash back",
                )
            )
        proof = dict(
            destination=chart[destination],
            amount=money(cents(str(obj["TotalAmt"]))),
            parts=parts,
        )
        verify(uid, proof, [(chart[account], value) for account, value in lines[uid]])
        result[uid] = proof
    return result


def summary(proofs):
    if not proofs:
        return None
    parts = [part for proof in proofs.values() for part in proof["parts"]]
    return dict(
        count=len(proofs),
        linked=sum("sourceId" in p for p in parts),
        deductions=money(sum(max(0, -cents(p["amount"])) for p in parts)),
        net=money(sum(cents(proof["amount"]) for proof in proofs.values())),
    )


def local(proof, accounts):
    return dict(
        proof,
        destination=accounts[proof["destination"]],
        parts=[dict(p, account=accounts[p["account"]]) for p in proof["parts"]],
    )


def connect(acts):
    """Recheck the local postings. Deposit links do not affect amounts applied."""
    by_id = {a["num"]: a for a in acts if a["imported"]}
    seen = set()
    for a in acts:
        proof = a["detail"].get("deposit")
        if not proof:
            continue
        uid = a["num"]
        require(
            a["imported"]
            and a["detail"].get("sourceEntity") == "Deposit"
            and a["detail"]["sourceId"] == uid,
            "Unexpected deposit details",
        )
        a["total"] = verify(
            uid, proof, [(l["account"], l["value"]) for l in a["lines"]]
        )
        for index, part in enumerate(proof["parts"]):
            if "sourceId" not in part:
                continue
            source = by_id.get(part["sourceId"])
            amount = cents(part["amount"])
            account = part["account"]
            identifier = (part["sourceId"], account, amount > 0)
            require(
                source
                and source["detail"]["sourceEntity"] == part["sourceEntity"]
                and source["detail"]["sourceId"] == part["sourceId"]
                and identifier not in seen
                and postings((l["account"], l["value"]) for l in source["lines"])[
                    account, amount > 0
                ]
                == abs(amount),
                f"Unmatched deposit link on {uid}",
            )
            seen.add(identifier)
            a.setdefault("depositLinks", []).append(
                dict(
                    id=source["id"],
                    index=index,
                    amount=amount,
                    reference=source["detail"].get("sourceRef") or source["num"],
                )
            )
            source.setdefault("depositLinks", []).append(
                dict(id=a["id"], amount=amount)
            )
