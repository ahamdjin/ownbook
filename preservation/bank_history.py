"""Restore only independently matched bank evidence, scoped to an account and transaction."""
from collections import Counter, defaultdict

from migration import require
from preservation.reader import amount, day
from qbo_reports import token
from .manual import normalize_dates
from .reference_fields import version

COLUMNS = {
    "account": "account bankaccount accountname bankaccountname",
    "date": "date transactiondate",
    "end": "statementdate statementendingdate statementenddate reconciliationdate",
    "ref": "reference ref number num documentnumber",
    "id": "transactionid journalid txnid",
    "flag": "cleared clr reconciled isreconciled status",
    "closing": "statementendingbalance statementbalance closingbalance endingbalance",
    "opening": "statementopeningbalance openingbalance beginningbalance",
    "amount": "amount netamount",
}
KEYS = {alias: key for key, words in COLUMNS.items() for alias in words.split()}


def read(title, rows, origin, *, strict=False, xero=False):
    for i, row in enumerate(rows[:32]):
        keys = [KEYS.get(token(s)) for s in row]
        if strict:
            extra = {"reconciled":"reconciled", "isreconciled":"reconciled",
                     "withdrawal":"withdrawal", "deposit":"deposit", "status":"status"}
            if origin.get("connectionVersion"):
                from .reference_fields import TRANSACTION_DATES, match_aliases
                if version(origin) >= 3:
                    extra.update(dict.fromkeys(TRANSACTION_DATES, "date"))
                extra.update({k: "id" for k, label in match_aliases(origin).items()
                              if label == "Transaction ID" or (xero and label == "Journal number")})
            if strict == 2:
                extra.update(debit="debit", credit="credit", moneyout="moneyout", moneyin="moneyin")
            keys = [extra.get(token(s), k) for k,s in zip(keys,row)]
        if not ("account" in keys and {"flag","reconciled","status"} & set(keys) and {"ref", "id"} & set(keys)
                and ("closing" in keys or "reconcil" in token(title))):
            continue
        from .financial_columns import date_columns, merge_dates
        dates = date_columns(keys, row, origin)
        require(all(n == 1 or (k == "date" and dates) for k, n in Counter(keys).items() if k),
                title + " repeats a bank column.")
        origin["header"] = i
        records = []
        for line, values in enumerate(rows[i+1:], i+2):
            if not any(values):
                continue
            cells = merge_dates(dates, values, origin, f"{title} row {line}")
            record = {k: v for k, v in zip(keys, cells) if k and v}
            record["_row"] = str(line)
            record["_at"] = f"{title} row {line}"
            require(record.get("account") and (record.get("ref") or record.get("id")),
                    record["_at"] + " needs a bank account and transaction reference.")
            if strict:
                at = record["_at"]
                if version(origin) >= 9:
                    states = bank_flags(record, ("flag", "status", "reconciled"), at)
                    record["_flags"] = states
                    if states:
                        settled = states.get("reconciled", states.get("cleared"))
                        record["flag"] = "Yes" if settled else "No"
                        record["_marked"] = bool(states.get("cleared") and not settled)
                elif record.get("status"):
                    status = flag(record["status"])
                    require(not record.get("flag") or status == flag(record["flag"]),
                            at + " has conflicting cleared flags.")
                    record.setdefault("flag", record["status"])
                if version(origin) < 9 and record.get("reconciled"):
                    settled = flag(record["reconciled"])
                    marked = flag(record.get("flag"))
                    require(not settled or marked is not False, at + " reconciled line is uncleared.")
                    record["_marked"] = bool(marked and not settled)
                    record["flag"] = record["reconciled"]
                if strict == 2:
                    for key, aliases in (("deposit", ("credit", "moneyin")),
                                         ("withdrawal", ("debit", "moneyout"))):
                        for alias in aliases:
                            if alias in record:
                                require(amount(record.setdefault(key, record[alias])) == amount(record[alias]),
                                        at + " has conflicting bank " + key + " columns.")
                if record.get("deposit") or record.get("withdrawal"):
                    from qbo_migration import dollars
                    from .financial_columns import bank_amount
                    signed = amount(record["amount"]) if "amount" in record else None
                    record["amount"] = dollars(bank_amount(
                        amount(record.get("deposit", "")), amount(record.get("withdrawal", "")), signed, at
                    ))
            records.append(record)
        return "BankReconciliation", records
    return "Archive only", []


def flag(value):
    if not value:
        return None
    code = token(value)
    if code in ("r", "reconciled", "yes", "y", "true", "1", "c", "cleared") or value in ("✓", "✔", "√", "*"):
        return True
    require(code in ("no", "n", "false", "0", "open", "uncleared", "unreconciled", "unmatched"),
            "Unrecognized bank clearing status " + value + ". Check the reconciliation export.")
    return False


def merge_flags(target, incoming, message):
    """Missing evidence is unknown. Reconciliation implies clearing, never the converse."""
    for key, value in incoming.items():
        require(target.setdefault(key, value) == value, message)
    require(not target.get("reconciled") or target.get("cleared") is not False,
            message + " A reconciled line is uncleared.")


def bank_flags(source, columns, at):
    states = {}
    for col in columns:
        value = source.get(col)
        if not value:
            continue
        reconciled = col in ("reconciled", "isreconciled") or token(value) in (
            "r", "reconciled", "unreconciled")
        kind = "reconciled" if reconciled else "cleared"
        merge_flags(states, {kind: flag(value)}, "Conflicting bank flags for " + at)
    return states


def restore(rows, meta, entries, roles):
    """entries contain uid, ISO date, reference, original object, and (account, cents, source row)."""
    pending = {}
    separate = version(meta) >= 9
    current = defaultdict(dict)
    latest = {}
    by_ref = defaultdict(set)
    by_id, marks, values, objects = {}, {}, Counter(), {}
    for uid, date, ref, obj, lines in entries:
        objects[uid] = obj
        for account, value, line in lines:
            if roles[account] != "BANK":
                continue
            key = account, uid
            by_ref[account, ref].add(key)
            by_id[key] = date, ref
            values[key] += value
            for source in (line, line.get("_ledger", {})):
                columns = ("clr", "cleared", "reconciled", "isreconciled")
                if separate:
                    if any(source.get(col) for col in columns):
                        merge_flags(current[key], bank_flags(source, columns, uid),
                                    "Conflicting bank flags for " + uid)
                    continue
                for col in columns:
                    if not source.get(col):
                        continue
                    status = flag(source[col])
                    if meta.get("evidenceVersion") and col in ("clr","cleared") and (
                            source.get("reconciled") or source.get("isreconciled")):
                        reconciled = flag(source.get("reconciled") or source.get("isreconciled"))
                        require(status or not reconciled, "Conflicting bank flags for " + uid)
                        if status and not reconciled:
                            pending[key, None] = True
                        continue
                    require(marks.setdefault(key, status) == status, "Conflicting bank flags for " + uid)
    statements = defaultdict(list)
    history = defaultdict(dict)
    revised = meta.get("manualAudit") == 2
    for row in rows:
        at, account = row["_at"], row["account"]
        status = flag(row.get("flag"))
        require(status is not None, at + " needs a cleared or open status.")
        date = day(row["date"]) if row.get("date") else None
        ref = row.get("ref")
        if row.get("id"):
            uid = row["id"].lstrip("#")
            if "tenantName" in meta:
                if meta.get("connectionVersion"):
                    from .connections import journal_number
                    number = journal_number(uid)
                    require(number is not None, at + " needs a numeric Journal ID.")
                    uid = str(number)
                uid = "j" + uid
            options = [(account, uid)]
        else:
            options = by_ref[account, ref]
        matches = [k for k in options if k in by_id and (not date or by_id[k][0] == date)
                   and (not ref or by_id[k][1] == ref)
                   and (not row.get("amount") or amount(row["amount"]) == values[k])]
        require(len(matches) == 1, at + " needs one matching bank transaction. Check the date, ID and amount.")
        key, = matches
        if meta.get("connectionVersion"):
            row["_transaction"] = key[1]
        end = None
        # Open lines can carry the same statement totals as reconciled ones.
        if (status and row.get("closing")) or (meta.get("manualAudit") and
                (row.get("opening") or row.get("closing") or row.get("end"))):
            if row.get("end"):
                end_row = {"date": row["end"]}
                normalize_dates([end_row], meta.get("dateOrder", "MDY"), at)
                end = day(end_row["date"])
            else:
                end = date
            require(end and by_id[key][0] <= end <= meta.get("through", "9999-12-31"),
                    at + " needs a valid statement date.")
            statements[account, end].append((key, row))
        previous = history[key]
        require(not previous or (revised and end and None not in previous and end not in previous),
                at + " repeats or contradicts a bank transaction.")
        previous[end] = status
        if separate and (key not in latest or end > latest[key][0]):
            latest[key] = end, row["_flags"]
        if row.get("_marked"):
            pending[key,end] = True
    if separate:
        # Journal and ledger flags describe the current state. A prior open
        # snapshot may legitimately precede a later cleared or reconciled one.
        for key, (end, states) in latest.items():
            message = "Bank history contradicts a bank transaction " + key[1] + "."
            merge_flags(current[key], states, message)
            if end:
                merge_flags(current[key], {"reconciled": history[key][end]}, message)
                if current[key].get("cleared") and not history[key][end]:
                    pending[key, end] = True
        for key, states in current.items():
            if key not in latest or not latest[key][0]:
                marks[key] = any(states.values())
    for key, timeline in history.items():
        if separate and None in timeline:
            continue
        ordered = [timeline[d] for d in sorted(timeline)]
        require(not any(ordered[:-1]) and marks.setdefault(key, ordered[-1]) == ordered[-1],
                "Bank history repeats or contradicts a bank transaction " + key[1] + ".")
    balances = Counter()
    proofs = defaultdict(list)
    for (account, end), parts in sorted(statements.items()):
        opening = balances[account]
        cleared = [k for k, _ in parts if history[k][end]]
        closing = opening + sum(values[k] for k in cleared)
        require(any(r.get("closing") for _, r in parts),
                f"Bank statement for {account} on {end} needs a closing balance.")
        require(all(values[k] and (not r.get("closing") or amount(r["closing"]) == closing) and
                    (not r.get("opening") or amount(r["opening"]) == opening) for k, r in parts),
                f"Bank statement for {account} on {end} does not balance. Include earlier statements and check cleared amounts.")
        balances[account] = closing
        for key, _ in parts:
            # Keep the statement even when none of its entries are cleared.
            proof = dict(day=end, opening=opening, closing=closing)
            if not history[key][end]:
                proof["cleared"] = False
                if pending.get((key,end)) or pending.get((key,None)):
                    proof["marked"] = True
            proofs[key].append(proof)
    for key, timeline in proofs.items():
        marks[key] = timeline if len(timeline) > 1 else timeline[0]
    for key, end in pending:
        if key not in proofs and not marks.get(key):
            marks[key] = True
    for (account, uid), proof in marks.items():
        if proof:
            objects[uid].setdefault("BankEvidence", {})[account] = proof


def seed(conn, controls, accounts, activities):
    statements = {}
    for uid, proof in controls.get("manualDetails", {}).items():
        for account, item in proof.get("bankEvidence", {}).items():
            bank, act = accounts[account], activities[uid]
            if item is True:
                conn.exec_driver_sql("INSERT INTO account_flags VALUES(?,?)", (bank, act))
                continue
            timeline = item if isinstance(item, list) else [item]
            if timeline[-1].get("marked"):
                conn.exec_driver_sql("INSERT INTO account_flags VALUES(?,?)", (bank, act))
            for item in timeline:
                key = bank, item["day"]
                if key not in statements:
                    statements[key] = conn.exec_driver_sql(
                        "INSERT INTO statements(account,day,opening,closing) VALUES(?,?,?,?)",
                        (*key, item["opening"], item["closing"])).lastrowid
                if not item.get("cleared", True):
                    continue
                conn.exec_driver_sql("INSERT INTO cleared SELECT ?,?,txn FROM activity WHERE id=?",
                                     (statements[key], bank, act))


def verify(state, controls, actual, accounts):
    directory = {(r["kind"], r["source_id"]): r["local_id"] for r in state["sourceDirectory"]}
    statements = {(r["account"], r["day"]): r for r in state["statements"]}
    for uid, proof in controls.get("manualDetails", {}).items():
        act = actual[uid]
        if ref := proof.get("contact"):
            require(act["contact"] and act["contact"] == directory.get(tuple(ref)),
                    "Reopened contact differs for " + uid)
        for field in ("description", "revisionOf", "prepayment"):
            if field in proof:
                require(act["detail"].get(field) == proof[field], "Reopened " + field + " differs for " + uid)
        for account, item in proof.get("bankEvidence", {}).items():
            bank = accounts[account]
            if item is True:
                require(bank in act.get("marked", []), "Missing cleared flag on " + uid)
            else:
                timeline = item if isinstance(item, list) else [item]
                for entry in timeline:
                    record = statements.get((bank, entry["day"]))
                    require(record and all(record[k] == entry[k] for k in ("day", "opening", "closing")),
                            "Reopened bank statement differs for " + uid)
                final = timeline[-1]
                if final.get("marked"):
                    require(bank in act.get("marked", []), "Missing cleared flag on " + uid)
                require((bank in act["cleared"]) == final.get("cleared", True),
                        "Reopened bank statement differs for " + uid)
                if final.get("cleared", True) and "clearedOn" in act:
                    require(act["clearedOn"].get(bank) == final["day"],
                            "Reopened clearing date differs for " + uid)
