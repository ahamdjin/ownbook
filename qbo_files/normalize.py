"""Map QuickBooks US accrual exports to the same typed inputs as the API."""

import re
from collections import Counter, defaultdict
from hashlib import sha256

from migration import cents, require
from preservation.manual import mapped as mapped_fields
from qbo_migration import LISTS, ROLES, TXNS, TYPES, dollars, token
from relationships import DOCUMENTS, TARGET
from preservation.reference_fields import version

from .checks import movements
from .identities import ADVANCES, Identities
from preservation.reader import amount, day


def ident(kind, name):
    return kind[:3] + sha256(name.encode()).hexdigest()[:20]


STAMP = re.compile(
    r"(?:Monday|Tuesday|Wednesday|Thursday|Friday|Saturday|Sunday), [A-Za-z]+ "
    r"\d{1,2}, \d{4} \d{1,2}:\d{2}(?::\d{2})? [AP]M GMT(?:Z|[+-]\d{1,2}(?::\d{2})?)"
    r"(?: - (?:Accrual|Cash) Basis)?"
)


def total(r):
    if STAMP.fullmatch(r["_label"]) and len(r) == 4 and ("_group0" in r or "account" in r):
        return True
    # A company such as Total Office Supply or account Total Revenue is data.
    if any(
        r.get(k)
        for k in (
            "id",
            "ref",
            "role",
            "type",
            "item",
            "email",
            "address",
            "payment",
            "target",
            "applied",
        )
    ):
        return False
    if r.get("date"):
        # A report without an empty grouping column can put a footer in Date.
        # Never classify a row with a transaction or account as a footer.
        if r.get("account") or r.get("name") or r["date"] != r["_label"]:
            return False
    return (
        r["_label"]
        .lower()
        .startswith(
            (
                "total for ",
                "grand total",
                "accrual basis",
                "cash basis",
                "net change",
            )
        )
        or r["_label"].lower() == "total"
    )


def where(r):
    return r["_title"] + " row " + r["_row"]


def account_type(value):
    key = token(value)
    mapped = {token(k): k for k in ROLES}
    mapped.update(
        accountsreceivablear="Accounts Receivable",
        accountspayableap="Accounts Payable",
        expenses="Expense",
        otherexpenses="Other Expense",
        othercurrentassets="Other Current Asset",
        fixedassets="Fixed Asset",
        otherassets="Other Asset",
        othercurrentliabilities="Other Current Liability",
        longtermliabilities="Long Term Liability",
        creditcards="Credit Card",
    )
    require(key in mapped, "Unsupported QuickBooks account type " + value)
    return mapped[key]


def check_party_id(row, role, party, at, meta):
    if version(meta) >= 2:
        from preservation.connections import party_ids
        keys = set(party_ids(role, party.get("SourceKeys", [])))
        for label, column in (("Contact", "_genericContactId"), ("Customer", "customerid"), ("Vendor", "vendorid")):
            if value := row.get(column):
                require(label in ("Contact", role), at + " has the wrong party type.")
                require((label + " ID", value) in keys, at + " needs a matching " + label + " ID. Check the contact list.")
        return
    if row.get("_genericContactId"):
        require(any(k in ("Contact ID", role + " ID") and v == row["_genericContactId"]
                    for k, v in party.get("SourceKeys", [])), at + " needs a matching contact ID.")
    opposite = "vendorid" if role == "Customer" else "customerid"
    require(not row.get(opposite), at + " has the wrong party type.")
    if value := row.get(role.lower() + "id"):
        require(any(k == role + " ID" and v == value for k, v in party.get("SourceKeys", [])),
                at + " needs a matching " + role + " ID. Check the contact list.")


def directory(groups, *, details=False, source=None):
    entities = {k: {} for k in (*LISTS, *TXNS, "Item")}
    byname = defaultdict(dict)
    source_ids = {}
    for kind in ("Account", "Customer", "Vendor", "Item"):
        for r in groups.get(kind, []):
            revised = (source or {}).get("manualAudit") == 2
            if total(r) and not (revised and kind in ("Customer", "Vendor", "Item")):
                continue
            label = (
                r.get("account")
                if kind == "Account"
                else r.get("item")
                if kind == "Item"
                else None
            ) or r.get("name")
            require(label, where(r) + " needs a name.")
            uid = ident(kind, label)
            if revised and kind == "Item":
                if r.get("sku"):
                    uid = ident(kind, "sku\0" + r["sku"])
                elif version(source) >= 10 and r.get("itemId"):
                    uid = ident(kind, "itemId\0" + r["itemId"])
            require(uid not in entities[kind], "Duplicate " + kind + " name: " + label)
            for field, value in (r.get("_keys", []) if (source or {}).get("importChecks") else []):
                if field in ("Customer ID", "Vendor ID", "Product ID", "SKU", "Account ID", "Account code"):
                    previous = source_ids.setdefault((kind, field, value), label)
                    require(previous == label, where(r) + f" reuses {field} {value} from {previous}. Review the overlapping lists.")
            byname[kind][label] = uid
            obj = {"Id": uid, "Name": label}
            if r.get("_inactive"):
                obj["Active"] = False
            if kind == "Account":
                obj["AccountType"] = account_type(r.get("role") or r.get("type", ""))
                if details and r.get("detailtype"):
                    obj["AccountSubType"] = token(r["detailtype"])
            elif kind == "Item":
                obj.update(
                    Type={"service": "Service", "noninventory": "NonInventory"}.get(
                        token(r.get("type", "")), "Unmapped"
                    ),
                    Description=r.get("memo", ""),
                )
                if (source or {}).get("manualAudit"):
                    from preservation.directory import taxable
                    obj.update(Description=r.get("salesdescription") or r.get("memo", ""), Sku=r.get("sku", ""))
                    if r.get("taxable"):
                        obj.update(Taxable=taxable(r["taxable"], where(r)), SalesTaxCode=r["taxable"])
                if revised:
                    from preservation.line_evidence import product_rate
                    obj["UnitPrice"] = product_rate(r.get("price"), where(r))
                elif r.get("price"):
                    obj["UnitPrice"] = dollars(amount(r["price"]))
                if r.get("income") in byname["Account"]:
                    obj["IncomeAccountRef"] = {"value": byname["Account"][r["income"]]}
            else:
                obj.update(DisplayName=label)
                if r.get("email"):
                    obj["PrimaryEmailAddr"] = {"Address": r["email"]}
                if (source or {}).get("manualAudit"):
                    if number := r.get("phone") or r.get("phonenumber") or r.get("mobile"):
                        obj["PrimaryPhone"] = {"FreeFormNumber": number}
                if r.get("address"):
                    obj["BillAddr"] = {"Line1": r["address"]}
            if r.get("_custom"):
                obj["CustomField"] = mapped_fields(r["_custom"], source)
            if r.get("_keys"):
                obj["SourceKeys"] = r["_keys"]
            entities[kind][uid] = obj
    return entities, byname


def compare_postings(expected, supplied, report):
    """Check both directions and multiplicity even when the closing balance is right."""
    if expected == supplied:
        return
    difference = (expected - supplied) or (supplied - expected)
    day_, account, debit, credit = next(iter(difference))
    side = "debit" if debit else "credit"
    raise ValueError(
        f"{report} disagrees on {day_} for {account}. Check the {side} of "
        f"{dollars(debit or credit)} and any repeated or missing rows."
    )


def opening_label(row):
    return token(row.get("date") or row["_label"]) in {
        "beginningbalance",
        "openingbalance",
    }


def ledger_control(groups, roles, period, postings, details):
    proofs = []
    for key in ("GeneralLedger", "TrialBalance"):
        if key not in groups:
            continue
        totals = Counter()
        group = ""
        for r in groups[key]:
            if total(r):
                continue
            name = r.get("account") or r.get("_group0") or group
            if key == "TrialBalance":
                name = name or r.get("name") or r["_label"]
            if key == "GeneralLedger" and (not r.get("date") or opening_label(r)):
                if opening_label(r):
                    require(
                        not any(
                            amount(r.get(k, ""))
                            for k in ("amount", "balance", "credit", "debit")
                        ),
                        "Include the entire history with zero beginning balances.",
                    )
                    continue
                if not any(k in r for k in ("debit", "credit", "amount")):
                    group = r["_label"]
                    continue
                raise ValueError(where(r) + " needs a date.")
            if key == "GeneralLedger":
                require(
                    period[0] <= day(r["date"]) <= period[1],
                    where(r) + " is outside the import dates.",
                )
            require(name, where(r) + " needs an account.")
            require(
                name in roles or key == "TrialBalance",
                where(r) + " has an unknown account " + name,
            )
            if "debit" in r or "credit" in r:
                dr, cr = amount(r.get("debit", "")), amount(r.get("credit", ""))
                require(
                    min(dr, cr) == 0,
                    where(r) + " needs one nonnegative debit or credit.",
                )
                net = dr - cr
            elif key == "GeneralLedger" and "amount" in r:
                net = amount(r["amount"])
                if roles[name] in (
                    "EQUITY",
                    "PAYABLE",
                    "CURRENT_LIABILITY",
                    "NON_CURRENT_LIABILITY",
                    "OPERATING_REVENUE",
                    "NON_OPERATING_REVENUE",
                ):
                    net = -net
            else:
                raise ValueError(where(r) + " needs debit and credit values.")
            if key == "GeneralLedger":
                require(
                    net,
                    where(r)
                    + " has an unconfirmed zero-value posting. Check it against a connected backup.",
                )
                posting = day(r["date"]), name, max(net, 0), max(-net, 0)
                postings[posting] += 1
                details[posting].append(r)
            if key == "TrialBalance":
                require(
                    name in roles or net == 0,
                    where(r) + " has an unknown account " + name,
                )
                require(
                    name not in totals,
                    where(r) + " repeats trial balance account " + name,
                )
            totals[name] += net
        require(totals, "Empty " + key)
        proofs.append((key, totals))
    return proofs


def reconcile(groups, roles, period, net, expected, identities, *, meta=None, lines=(), evidence=None):
    postings = Counter()
    details = defaultdict(list)
    proofs = ledger_control(groups, roles, period, postings, details)
    for name, totals in proofs:
        if name == "TrialBalance" and meta and meta.get("importChecks") == 2:
            from preservation.integrity import trial
            from .checks import report_totals
            net = trial(meta, period[1], roles, ((r[1], r[6], r[7]-r[8]) for r in lines), net, totals, evidence=groups)
            report_totals(groups[name], sum(max(v, 0) for v in net.values()),
                          sum(max(-v, 0) for v in net.values()), "Trial Balance")
        for acc in sorted(set(totals) | set(net)):
            require(
                totals[acc] == net.get(acc, 0)
                and (name != "GeneralLedger" or acc in totals),
                f"{name} disagrees with the journal for {acc}. Check dates and accrual basis.",
            )
    if "GeneralLedger" in groups:
        compare_postings(expected, postings, "General Ledger")
        identities.check(details, "General Ledger", evidence=evidence)
    return [k for k, _ in proofs]


class MissingLinks(ValueError):
    def __init__(self, pending):
        super().__init__(
            "Missing payment allocations. Match payments below or add a CSV with Payment No, Applied To and Amount Applied."
        )
        self.pending = pending


def journal_rows(records):
    """Recognize an Intuit subtotal only when the preceding group proves it."""
    debit = credit = count = 0
    for row in records:
        if total(row):
            debit = credit = count = 0
            yield row
            continue
        dr, cr = (amount(row.get(k, "")) for k in ("debit", "credit"))
        fields = row.keys() - {"_title", "_label", "_row"}
        if fields and fields <= {"debit", "credit"}:
            require(
                count >= 2 and debit == credit == dr == cr,
                where(row) + " has an unmatched journal subtotal. Check the export.",
            )
            debit = credit = count = 0
            yield dict(row, _label="TOTAL")
            continue
        debit += dr
        credit += cr
        count += 1
        yield row


def payment_rows(groups, meta, evidence_rows, batches, roles, entities):
    """Apply explicit detail first. A journal amount is usually a posting, not an allocation."""
    yield from groups.get("Applications", [])
    if version(meta) < 3:
        for row in groups["Journal"]:
            if row.get("target") and (version(meta) < 2 or row.get("applied") or row.get("amount")):
                yield row
        return

    for uid, rows in evidence_rows.items():
        kind = batches[uid][0][2]
        if kind not in TARGET:
            continue
        control = "RECEIVABLE" if kind == "Payment" else "PAYABLE"
        # Separate detail already supplied the split. Its targets are still
        # checked against the journal by the shared reference directory.
        supplied = bool(entities[kind][uid].get("Line"))
        for row in rows:
            if not row.get("target"):
                continue
            if row.get("applied") or (not supplied and row.get("amount") and roles.get(row.get("account")) == control):
                yield dict(row, paymentid=row.get("paymentid") or uid)


def normalize(groups, meta, *, review=None):
    from preservation.evidence import check_inventory
    check_inventory(groups)
    period = meta["from"], meta["through"]
    from .postings import paired_rows, evidence
    from .settlements import close_reports

    upgraded = meta.get("reportVersion") == 2
    entities, names = directory(groups, details=upgraded, source=meta)
    chart = {v["Name"]: v for v in entities["Account"].values()}
    require(entities["Account"], "Add the Account List with account names and types.")
    require(
        groups.get("Journal"),
        "Add the QuickBooks Journal with debit and credit columns.",
    )
    roles = {v["Name"]: ROLES[v["AccountType"]] for v in entities["Account"].values()}
    retained = [v["Name"] for v in chart.values() if v.get("AccountSubType") == "retainedearnings"]
    if len(retained) == 1:
        meta = dict(meta, _retained=retained[0])
    due = {}
    custom = defaultdict(dict)
    custom_lines = defaultdict(list)
    line_labels = defaultdict(set)
    explicit_ids = set()
    batches = defaultdict(list)
    evidence_rows = defaultdict(list)
    strict = meta.get("importChecks") == 2
    current = None
    group = ""
    complete = upgraded and bool(groups.get("GeneralLedger") and groups.get("TrialBalance"))
    input_groups = groups
    if complete:
        records, groups, markers = paired_rows(groups)
        if review is not None and markers:
            review["nonpostingLines"] = markers
    else:
        records = journal_rows(groups["Journal"])
    for r in records:
        if total(r):
            current = None
            group = ""
            continue
        if not (r.get("debit") or r.get("credit")):
            require(
                not any(r.get(k) for k in ("date", "type", "account", "amount")),
                where(r) + " has no debit or credit.",
            )
            group = r["_label"]
            current = None
            continue
        uid = r.get("id") or r.get("_group0") or group
        if r.get("date") == "0-00-00":
            require(
                current
                and (not uid or uid == current)
                and not r.get("type")
                and sum(x[4] - x[5] for x in batches[current]),
                where(r) + " needs a dated transaction before this continuation line.",
            )
            r = dict(r, date="")
        if r.get("id"):
            explicit_ids.add(uid)
        if uid or r.get("date") or r.get("type"):
            if not uid and current and not sum(x[4] - x[5] for x in batches[current]):
                current = None
            if not uid and current:
                old = batches[current][0]
                require(
                    (not r.get("date") or day(r["date"]) == old[1])
                    and (not r.get("ref") or r["ref"] == old[6]),
                    where(r) + " needs a transaction ID.",
                )
            current = uid or current or ident("Journal", where(r))
        require(current, where(r) + " needs a transaction ID or a dated first line.")
        if meta.get("manualFields") == 4:
            custom_lines[current].append(r.get("_custom", {}))
        for label, value in r.get("_custom", {}).items():
            if custom[current].setdefault(label, value) != value:
                require(meta.get("manualFields") == 4,
                        where(r) + " has conflicting values for custom field " + label)
                line_labels[current].add(label)
        evidence_rows[current].append(r)
        previous = batches[current]
        first = previous[0] if previous else None
        date = day(r["date"]) if r.get("date") else first[1] if first else ""
        kind = (
            TYPES.get(token(r.get("type", "")))
            if r.get("type")
            else first[2]
            if first
            else None
        )
        if strict and token(r.get("type", "")) in ADVANCES:
            kind = ADVANCES[token(r["type"])]
        require(
            (kind in TXNS and (upgraded or kind not in ("CreditMemo", "VendorCredit")))
            or (upgraded and kind in ("SalesTaxPayment", "InventoryAdjustment")),
            where(r)
            + f" needs a supported transaction type. Review {r.get('type') or 'this transaction'} in the Journal.",
        )
        require(period[0] <= date <= period[1], where(r) + " is outside the period.")
        ref = r.get("ref") or (first[6] if first else "")
        require(
            not first or (date, kind, ref) == (first[1], first[2], first[6]),
            where(r) + " conflicts with transaction " + current,
        )
        if r.get("due") and kind in TARGET.values():
            deadline = day(r["due"])
            require(
                due.setdefault(current, deadline) == deadline,
                where(r) + " has conflicting due dates.",
            )
        account = r.get("account")
        require(
            account in roles,
            where(r) + " needs an Account List match for " + str(account),
        )
        previous.append(
            (
                current,
                date,
                kind,
                account,
                amount(r.get("debit", "")),
                amount(r.get("credit", "")),
                ref,
                r.get("name", ""),
                r.get("memo", ""),
            )
        )
    lines = [
        (uid, date, kind, ref, party, memo, acc, dr, cr)
        for batch in batches.values()
        for uid, date, kind, acc, dr, cr, ref, party, memo in batch
    ]
    net = movements(lines)
    if upgraded:
        from .checks import report_totals
        report_totals(groups["Journal"], sum(r[7] for r in lines), sum(r[8] for r in lines), "Journal")
        if "TrialBalance" in groups and meta.get("importChecks") != 2:
            report_totals(groups["TrialBalance"], sum(max(v, 0) for v in net.values()),
                          sum(max(-v, 0) for v in net.values()), "Trial Balance")
    require(
        reconcile(
            groups,
            roles,
            period,
            net,
            Counter((line[1], *line[6:]) for line in lines)
            if "GeneralLedger" in groups
            else None,
            Identities(lines, explicit_ids=explicit_ids)
            if "GeneralLedger" in groups
            else None,
            meta=meta, lines=lines,
            evidence=[r for batch in evidence_rows.values() for r in batch] if strict else None,
        ),
        "Add a full-period General Ledger or closing Trial Balance for an independent check.",
    )
    if meta.get("importChecks"):
        from preservation.periods import compare
        matches = compare(groups, meta, roles,
                          ((r[1], r[6], r[7] - r[8]) for r in lines))
        if review is not None:
            review["periodChecks"] = matches
            review["dateChecks"] = "GeneralLedger" if "GeneralLedger" in groups else "Totals"
    history = {}
    if strict:
        from .postings import revision_history
        history = revision_history(batches, evidence_rows, explicit_ids, roles)
        for uid in set(history.values()) | set(history):
            # Keep source fields on the version they came from.
            custom[uid].clear()
            custom_lines[uid] = [r.get("_custom", {}) for r in evidence_rows[uid]]
            line_labels[uid] = {label for line in custom_lines[uid] for label in line}
    journal = []
    refs = defaultdict(list)
    for uid, batch in batches.items():
        _, dt, kind, _, _, _, ref, _, _ = batch[0]
        gross, proof = evidence(batch, chart, complete) if upgraded else (sum(x[4] for x in batch), None)
        obj = {
            "Id": uid,
            "TxnDate": dt,
            "DocNumber": ref,
            "TotalAmt": dollars(gross),
            "Amount": dollars(gross),
        }
        if meta.get("manualAudit") == 2:
            from preservation.line_evidence import quickbooks_postings
            posted_tax = quickbooks_postings(evidence_rows[uid], batch, chart, kind, where)
            if kind in ("Invoice", "Bill"):
                obj["ReportTaxCents"] = posted_tax
        if uid in line_labels:
            labels = line_labels[uid]
            for label in labels:
                custom[uid].pop(label, None)
            obj["JournalFieldLines"] = [
                dict(CustomField=mapped_fields({k:v for k,v in row.items() if k in labels}, meta))
                for row in custom_lines[uid]
            ]
        if custom.get(uid):
            obj["CustomField"] = mapped_fields(custom[uid], meta)
        if uid in due:
            obj["DueDate"] = due[uid]
        if proof:
            obj["ReportProof"] = proof
        entities.setdefault(kind, {})[uid] = obj
        pid = ""
        if kind in DOCUMENTS or kind in ("CreditMemo", "VendorCredit"):
            parties = {x[7] for x in batch if x[7]}
            require(len(parties) == 1, "Missing or ambiguous party for " + uid)
            party = parties.pop()
            side = "Customer" if kind in ("Payment", "Invoice", "CreditMemo") else "Vendor"
            pid = ident(side, party)
            entities[side].setdefault(pid, {"Id": pid, "DisplayName": party})
            if meta.get("manualAudit") == 2:
                for row in evidence_rows[uid]:
                    check_party_id(row, side, entities[side][pid], where(row), meta)
                    if kind in ("Invoice", "Bill"):
                        require(not row.get(kind.lower() + "id") or row[kind.lower() + "id"] == uid,
                                where(row) + " has a conflicting document ID.")
            obj[side + "Ref"] = {"value": pid}
            obj["Balance"] = obj["TotalAmt"]
            obj["UnappliedAmt"] = "0.00"
            refs[kind, ref].append(uid)
        if strict:
            from preservation.integrity import describe
            sources = evidence_rows[uid]
            if description := describe(value for row in sources for value in (
                    row.get("memo"), row.get("_ledger", {}).get("memo"))):
                obj["PrivateNote"] = description
            if uid in history:
                obj["RevisionOf"] = history[uid]
            advance = any(token(row.get("type", "")) in ADVANCES for row in evidence_rows[uid])
            if advance:
                from preservation.integrity import prepayment
                obj["Prepayment"] = prepayment([(roles[r[3]], r[3], r[4]-r[5]) for r in batch],
                                                kind == "Purchase", ref or uid)
                obj.setdefault("PrivateNote", "Prepayment " + (ref or uid))
            if kind in ("Purchase", "SalesReceipt", "RefundReceipt") or advance or uid in history:
                parties = {value for row in sources for data in (row, row.get("_ledger", {}))
                           for value in (data.get("name"), data.get("payee")) if value}
                require(len(parties) <= 1 and (not advance or bool(parties)), "Missing or ambiguous payee on " + uid)
                if parties:
                    side = "Vendor" if kind == "Purchase" or (uid in history and batches[history[uid]][0][2] == "Bill") else "Customer"
                    party = parties.pop()
                    pid = ident(side, party)
                    entities[side].setdefault(pid, {"Id": pid, "DisplayName": party})
                    obj[side + "Ref"] = {"value": pid}
        journal.extend(
            (uid, dt, kind, names["Account"][acc], dr, cr, ref, pid, memo)
            for _, _, _, acc, dr, cr, _, _, memo in batch
        )
    payments = payment_rows(groups, meta, evidence_rows, batches, roles, entities)
    for row in payments:
        if total(row):
            continue
        pay = row.get("payment") or row.get("ref")
        target = row.get("target")
        revised = meta.get("manualAudit") == 2
        by_id = "paymentid" in row or "targetid" in row
        payment_id, target_id = row.get("paymentid"), row.get("targetid")
        if by_id:
            pay = payment_id or (pay if revised else None)
            target = target_id or (target if revised else None)
        pairs = []
        for pk, dk in TARGET.items():
            if (payment_id and pay not in entities[pk]) or (target_id and target not in entities[dk]):
                continue
            for p in [pay] if payment_id else refs[pk, pay]:
                for d in [target] if target_id else refs[dk, target]:
                    side = "CustomerRef" if pk == "Payment" else "VendorRef"
                    if entities[pk][p][side] == entities[dk][d][side]:
                        pairs.append((pk, p, dk, d))
        require(
            pay and target and len(pairs) == 1,
            where(row) + " needs unique payment and document references.",
        )
        pk, p, dk, d = pairs[0]
        if meta.get("manualAudit") == 2:
            payment, document = entities[pk][p], entities[dk][d]
            role = "Customer" if pk == "Payment" else "Vendor"
            contact = entities[role][payment[role + "Ref"]["value"]]
            at = where(row)
            require(row.get("_targetKind", dk) == dk, at + " has a conflicting bill or invoice target type.")
            require(row.get("_paymentTotal", cents(payment["TotalAmt"])) == cents(payment["TotalAmt"]),
                    at + " has a conflicting payment amount.")
            check_party_id(row, role, contact, at, meta)
            require(not row.get("id") or row["id"] == p, at + " has conflicting payment transaction IDs.")
            for field, expected in (("payment", payment["DocNumber"]), ("ref", payment["DocNumber"]),
                                    ("target", document["DocNumber"]), ("name", contact["DisplayName"])):
                require(not row.get(field) or row[field] == expected,
                        at + " has conflicting payment references. Check " + field + " against the IDs.")
            require(not row.get("date") or day(row["date"]) == payment["TxnDate"],
                    at + " has a conflicting payment date.")
            require(not any(link["LinkedTxn"][0]["TxnId"] == d for link in payment.get("Line", [])),
                    at + " repeats a payment allocation. Supply one amount per payment and document.")
        value = amount(row.get("applied") or row.get("amount", ""))
        require(value > 0, "Missing applied amount for " + p)
        doc = entities[dk][d]
        require(
            value <= cents(doc["Balance"]),
            where(row) + " exceeds the open document amount.",
        )
        entities[pk][p].setdefault("Line", []).append(
            {"Amount": dollars(value), "LinkedTxn": [{"TxnType": dk, "TxnId": d}]}
        )
        doc.setdefault("LinkedTxn", []).append({"TxnType": pk, "TxnId": p})
        doc["Balance"] = dollars(cents(doc["Balance"]) - value)
    if not complete and (entities["CreditMemo"] or entities["VendorCredit"]):
        raise ValueError("Add the General Ledger, Trial Balance and open balance reports to check credits.")
    if complete:
        close_reports(groups, entities, period[1], net, roles)
    # Only offer open documents for the same party. Never guess a match by amount.
    pending = []
    for kind, dk in TARGET.items():
        side = "Customer" if kind == "Payment" else "Vendor"
        field = side + "Ref"
        options = defaultdict(list)
        for doc in entities[dk].values():
            if cents(doc["Balance"]) > 0:
                options[doc[field]["value"]].append(
                    {
                        "id": doc["Id"],
                        "number": doc["DocNumber"],
                        "day": doc["TxnDate"],
                        "balance": doc["Balance"],
                    }
                )
        for obj in entities[kind].values():
            if obj.get("ReportSettlement"):
                continue
            left = cents(obj["TotalAmt"]) - sum(
                cents(x["Amount"]) for x in obj.get("Line", [])
            )
            require(left >= 0, "Applied amounts exceed payment " + obj["Id"])
            if left:
                party = obj[field]["value"]
                require(
                    options[party],
                    "No open "
                    + dk.lower()
                    + " matches payment "
                    + obj["Id"]
                    + ". Check the export or use the API.",
                )
                if len(pending) < 20 and len(options[party]) <= 100:
                    pending.append(
                        {
                            "id": obj["Id"],
                            "number": obj["DocNumber"],
                            "day": obj["TxnDate"],
                            "party": entities[side][party]["DisplayName"],
                            "kind": dk,
                            "remaining": dollars(left),
                            "options": options[party],
                        }
                    )
                elif not pending:
                    raise ValueError(
                        "Too many possible matches. Add payment allocations by CSV or use the API."
                    )
    if pending:
        raise MissingLinks(pending)
    if strict:
        from preservation.bank_history import restore
        restore(groups.get("BankReconciliation", []), meta, (
            (uid, batch[0][1], batch[0][6], entities[batch[0][2]][uid],
             [(r[3], r[4]-r[5], source) for r, source in zip(batch, evidence_rows[uid], strict=True)])
            for uid, batch in batches.items()), roles)
        from preservation.integrity import settlement
        for kind in ("Invoice", "Bill"):
            for uid, obj in entities[kind].items():
                for row in evidence_rows[uid]:
                    total_value, remaining = cents(obj["TotalAmt"]), cents(obj["Balance"])
                    if meta.get("manualAudit"):
                        from preservation.integrity import chronology
                        chronology(row, obj["TxnDate"], period[1], where(row))
                    settlement(row, total_value, remaining, where(row),
                               paid=None if obj.get("ReportSettlement") else total_value - remaining,
                               credited=None if obj.get("ReportSettlement") else 0)
    if groups.get("_references"):
        from preservation.report_fields import connect
        targets = {}
        for kind in TXNS:
            for uid, obj in entities.get(kind, {}).items():
                if uid in explicit_ids:
                    targets[kind, uid] = obj
                    targets["Transaction", uid] = obj
        connect(groups, meta, targets)
    if "mapping" in meta:
        from preservation.record_matching import link, directory as record_directory
        link(groups, meta, record_directory(entities, explicit_ids, meta.get("connectionVersion")),
             journal_rows=evidence_rows.items())
    if groups.get("_projection"):
        input_groups["_projection"] = groups["_projection"]
    return entities, journal
